"""Run against a fresh scripts/maitian_demo.py. Only writes to the disposable loopback demo."""
from datetime import date, timedelta

from playwright.sync_api import expect, sync_playwright

from maitian_demo import ORIGIN


def center(cell):
    rect = cell.bounding_box()
    return rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2


def open_as(browser, name, mobile=False):
    page = browser.new_page(viewport=dict(width=390 if mobile else 1320, height=900),
                            has_touch=mobile, is_mobile=mobile)
    page.set_default_timeout(5000)
    page.goto(ORIGIN + "/demo")
    page.get_by_text(name, exact=True).click()
    page.wait_for_url(ORIGIN + "/app/**")
    return page


def check(browser):
    page = open_as(browser, "林老师")
    page.locator(".fi-nav a[href='/app/calendar']").click()
    page.locator(".mt-cell").first.wait_for()
    admin = open_as(browser, "排班管理员")
    data = page.request.get(ORIGIN + "/api/institute/calendar").json()
    target = date.fromisoformat(data["today"]) + timedelta(days=6)

    def capacity():
        team = admin.request.get(ORIGIN + "/api/institute/team?date=" + str(target)).json()
        office = next(o for o in team["offices"] if o["id"] == data["office_id"])
        return next(s["remaining"] for s in office["slots"] if s["time"] == "09:00")

    def cell(row, col):
        return page.locator(f'.mt-cell[data-row="{row}"][data-col="{col}"]')

    def save():
        with page.expect_response(lambda r: r.request.method == "PUT" and r.url.endswith("/institute/calendar")) as response:
            page.locator(".mt-head .mt-submit").click()
        assert response.value.ok
        page.reload()
        page.locator(".mt-grid").wait_for()

    previous = capacity()
    expect(cell(0, 0)).to_have_attribute("data-state", "booked")
    expect(cell(0, 5)).to_have_attribute("data-state", "off")
    page.mouse.move(*center(cell(0, 5)))
    page.mouse.down()
    page.mouse.move(*center(cell(4, 6)), steps=5)
    expect(page.locator(".mt-cell[data-preview=true]")).to_have_count(10)
    page.mouse.move(*center(cell(1, 6)), steps=4)
    page.mouse.up()
    expect(cell(2, 6)).to_have_attribute("data-state", "off")
    expect(cell(1, 6)).to_have_attribute("data-state", "open")
    assert capacity() == previous
    save()
    expect(cell(0, 5)).to_have_attribute("data-state", "open")
    assert capacity() == previous + 1
    page.mouse.move(*center(cell(1, 6)))
    page.mouse.down()
    page.mouse.move(*center(cell(0, 5)), steps=4)
    page.mouse.up()
    save()
    assert capacity() == previous
    assert sorted(page.request.get(ORIGIN + "/api/institute/calendar").json()["availability"]) == sorted(data["availability"])
    admin.close()
    page.close()

    page = open_as(browser, "林老师", mobile=True)
    page.locator(".fi-nav a[href='/app/calendar']").tap()
    cell(0, 5).tap()
    expect(cell(0, 5)).to_have_attribute("data-state", "open")
    page.locator(".mt-save .mt-undo").tap()
    expect(cell(0, 5)).to_have_attribute("data-state", "off")
    page.locator(".mt-touch").tap()
    session = page.context.new_cdp_session(page)
    for event, row, col in [("touchStart", 0, 5), ("touchMove", 2, 6), ("touchEnd", 2, 6)]:
        x, y = center(cell(row, col))
        session.send("Input.dispatchTouchEvent", dict(type=event, touchPoints=[] if event == "touchEnd" else [dict(x=x,y=y)]))
    expect(cell(2, 6)).to_have_attribute("data-state", "open")
    page.locator(".mt-save .mt-undo").tap()
    expect(cell(2, 6)).to_have_attribute("data-state", "off")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.close()


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        check(browser)
        browser.close()
        print("Weekly selection, mobile touch, persistence and L3 capacity passed.")
