"""Run against a fresh local feishu_login_preview.py with Playwright Chromium and WebKit."""
import argparse
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from feishu_login_preview import ORIGIN


def exercise(browser, width, height, output):
    context = browser.new_context(viewport={"width": width, "height": height},
                                  is_mobile=width < 500, has_touch=width < 500)
    page = context.new_page()
    page.set_default_timeout(6000)
    errors = []
    def watch(tab):
        tab.on("pageerror", lambda err: errors.append(("script", urlsplit(tab.url).path)))
        tab.on("response", lambda r: errors.append((r.status, urlsplit(r.url).path)) if r.status >= 400 else None)
        tab.on("requestfailed", lambda r: errors.append(("network", urlsplit(r.url).path)))

    watch(page)

    def go(path):
        page.goto(ORIGIN + path)

    def reopen(path):
        nonlocal page
        page.close()
        page = context.new_page()
        page.set_default_timeout(6000)
        watch(page)
        go("/login")
        page.wait_for_url(ORIGIN + path)

    def click(selector):
        page.locator(selector).click()

    def auth(case):
        click("#authorize")
        click(f'[value="{case}"]')

    def capture(name):
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if output and browser.browser_type.name == "chromium":
            page.screenshot(path=output / (name + ".png"), full_page=True)

    def arrived(path):
        page.wait_for_url(ORIGIN + path)
        if path.startswith("/app/"):
            page.wait_for_load_state("networkidle")
            selector = "text=My availability" if path == "/app/calendar" else "h1:has-text('研究院总览')"
            page.locator(selector).first.wait_for()

    def stage(name):
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), name
        if output and browser.browser_type.name == "chromium":
            page.screenshot(path=output / f"{name}-{width}.png")

    def read_book():
        total = int(page.locator(".learn-progress progress").get_attribute("max"))
        assert total > 1
        click(".fi-intro a")
        for i in range(total):
            if i == 1:
                page.locator(".learn-progress progress[value='1']").wait_for()
                go("/app/handbook" if urlsplit(page.url).path == "/app/handbook" else "/app/journey")
                page.locator(".fi-intro a:has-text('继续阅读第 2 节')").click()
            page.locator(f".learn-progress progress[value='{i}']").wait_for()
            click(".fi-read-next button")
        if urlsplit(page.url).path == "/app/handbook":
            page.wait_for_url(ORIGIN + "/app/handbook?view=questions")
            count = int(page.locator(".qa-reader progress").get_attribute("max"))
            assert count == 26
            for index in range(count):
                mark = page.locator(f".qa-reader progress[value='{index}']")
                mark.wait_for()
                if index == 2:
                    page.reload()
                    mark.wait_for()
                assert not page.locator(".fi-action").count()
                click(".qa-reader .fi-read-next button")
        page.locator(".learn-page-end .fi-action button").wait_for()

    def fits(selector):
        assert page.locator(selector).evaluate("e => e.getBoundingClientRect().bottom <= innerHeight"), selector

    go("/login")
    capture({1320: "desktop", 390: "mobile", 320: "small"}[width])
    fits("#authorize")
    fits("#other summary")
    assert not page.locator(".bind").is_visible()
    assert not page.locator("[href*='mode=password']").is_visible()
    if browser.browser_type.name == "chromium":
        page.keyboard.press("Tab")
        page.keyboard.press("Tab")
    else:
        page.locator("#authorize").focus()
    assert page.locator("#authorize").evaluate("e => document.activeElement === e")
    click("#other summary")
    fits(".bind")
    fits("[href*='mode=password']")
    if width < 500:
        capture("other-mobile" if width == 390 else "other-small")
    page.locator("#other summary").press("Space")
    assert not page.locator(".bind").is_visible()
    page.locator("#other summary").press("Enter")
    click(".bind")
    if width == 390:
        capture("bind-mobile")
    fits(".back")
    if width > 500:
        assert page.locator("#user").evaluate("e => e === document.activeElement")
    page.locator("#user").focus()
    page.keyboard.press("Tab")
    assert page.locator("#pwd").evaluate("e => e === document.activeElement")
    click(".back")
    page.locator(".bind").wait_for()
    click("#authorize")
    arrived("/simulate")
    page.go_back()
    assert page.locator("#authorize").inner_text() == "使用飞书登录"
    auth("new")
    arrived("/auth/feishu/confirm")
    if width != 320:
        capture("confirm" if width > 500 else "confirm-mobile")
    fits(".back")
    click("form button")
    page.wait_for_url(ORIGIN + "/app/handbook")
    page.locator(".fi-intro a").wait_for()
    assert page.locator(".fi-nav [aria-disabled]").count() == 2
    assert page.locator(".learn-exam").count() == 0
    stage("handbook")
    reopen("/app/handbook")
    page.locator(".fi-intro a").wait_for()
    read_book()
    go("/logout")
    auth("again")
    page.wait_for_url(ORIGIN + "/app/handbook")
    click(".fi-intro .fi-action button")
    page.locator(".fi-next a").wait_for()
    stage("ready")
    click(".fi-next a")
    arrived("/app/calendar")
    click(".fi-nav a[href='/app/journey']")
    page.locator(".fi-next button").wait_for()
    stage("enroll")
    click(".fi-next button")
    page.locator(".fi-intro a").wait_for()
    assert page.locator(".learn-exam").count() == 0
    stage("l2")
    read_book()
    click(".learn-page-end .fi-action button")
    page.locator(".learn-exam h1").wait_for()
    assert page.locator(".mt-user small").inner_text() == "L1"
    page.locator(".fi-home select").select_option("journey")
    page.locator(".fi-home").get_by_text("已保存", exact=True).wait_for()
    reopen("/app/journey")
    page.locator(".learn-journey").wait_for()
    go("/logout")
    auth("again")
    page.wait_for_url(ORIGIN + "/app/journey")
    page.locator(".learn-journey").wait_for()
    page.get_by_text("后续课程", exact=True).wait_for()
    go("/logout")
    for case, message in [("cancel", "取消"), ("outside", "教师群"), ("offline", "稍后"), ("tenant", "组织")]:
        auth(case)
        assert message in page.inner_text("#err")
        if case == "outside" and width == 390:
            capture("group-mobile")
    click(".bind")
    for choice in ("second", "owner"):
        click("#demoFill")
        click("#submitBtn")
        click(f"[value={choice}]")
        if choice == "second":
            assert "冲突" in page.inner_text("#err")
    arrived("/platforms")
    reopen("/platforms")
    click("a[href='/app/institute']")
    arrived("/app/institute")
    go("/logout")
    auth("owner")
    arrived("/platforms")
    go("/logout")
    auth("second")
    arrived("/app/calendar")
    reopen("/app/calendar")
    arrived("/app/calendar")
    go("/logout")
    go("/login?next=/app/institute")
    click("#other summary")
    click("[href*='mode=password']")
    assert page.evaluate("safeNext('/.//example.invalid')") == "/platforms"
    click("#demoFill")
    page.locator("#pwd").press("Enter")
    arrived("/app/institute")
    assert not errors, errors
    context.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    with sync_playwright() as pw:
        for engine in (pw.chromium, pw.webkit):
            browser = engine.launch()
            for width, height in [(1320, 900), (390, 844), (320, 568)]:
                exercise(browser, width, height, args.screenshots)
                print(f"{engine.name} {width}×{height} passed", flush=True)
            browser.close()
