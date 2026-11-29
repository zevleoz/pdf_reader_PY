# -*- coding: utf-8 -*-
"""Flash 13 浏览器走查：/app/minutes 解读会纪要工作区。

从仓库根目录运行::

    python scripts/audit_flash13_minutes_browser.py

全程使用临时 SQLite（DATABASE_URL 在 import db 之前设置）与合成学生/职员/纪要；
AI 调用由本进程内 stub 返回固定 Markdown，不联网。输出为逐条断言结果，
截图写入 /tmp/flash13-minutes-*.png。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from datetime import date
from pathlib import Path

REPO = str(Path(__file__).resolve().parent.parent)
sys.path.insert(0, REPO)
TMP = tempfile.mkdtemp(prefix="flash13_browser_")
os.environ["DATABASE_URL"] = "sqlite:///%s/audit.db" % TMP

import db as _db            # noqa: E402
import app_utils            # noqa: E402
from blueprints import tools as tools_bp   # noqa: E402

PORT = 5097
BASE = "http://127.0.0.1:%d" % PORT
MARKDOWN = (
    "**一、执行摘要**\n"
    "学生近期在数学作业上出现明显拖延，家长希望调整晚间节奏。\n\n"
    "**二、心力**\n"
    "- 情绪整体稳定\n"
    "- 对成绩有焦虑\n\n"
    "**三、后续行动项**\n"
    "- [ ] 家长本周记录三次作业时长\n"
)
RESULTS = []


def rec(name, ok, detail=""):
    RESULTS.append((name, bool(ok), detail))
    print("%s  %-46s %s" % ("PASS" if ok else "FAIL", name, detail))


class FakeResponse:
    def read(self):
        return json.dumps({
            "choices": [{"message": {"content": MARKDOWN}}],
            "usage": {"total_tokens": 128},
        }).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def main():
    tools_bp.urlopen_with_retry = lambda req, timeout=None: FakeResponse()

    import app as app_module
    application = app_module.create_app()
    application.config["TESTING"] = True
    application.config["WTF_CSRF_ENABLED"] = False

    pw = "audit-pass-1"
    _db.ensure_locations()
    office_id = _db.list_locations()[0]["id"]
    users = {
        "admin": _db.create_user("f13b-admin", pw, "admin", display_name="审计管理员"),
        "adv": _db.create_user("f13b-adv", pw, "advisor", advisor_name="甲顾问",
                               display_name="甲顾问"),
        "summary": _db.create_user("f13b-sum", pw, "advisor", advisor_name="甲顾问",
                                   display_name="甲顾问（概要）", detail_level="summary"),
        "viewer": _db.create_user("f13b-view", pw, "viewer", display_name="只读"),
        "front": _db.create_user("f13b-front", pw, "front", display_name="前台",
                                 office_id=office_id),
    }
    sid = _db.create_student("纪要同学", grade="10", advisor_name="甲顾问")
    with _db.Session(_db.engine) as sess:
        rep = _db.Report(student_id=sid, report_date=date(2026, 11, 5), pdf_path="r.pdf",
                         data_json=json.dumps({"schema_124": [
                             {"code": "001", "label": "学习动机-自我效能感",
                              "value": "62", "type": "number"}]}))
        sess.add(rep)
        sess.commit()
        rid = rep.id
    old_minutes = _db.add_minutes(sid, rid, "旧逐字稿" * 20, MARKDOWN)
    with _db.Session(_db.engine) as sess:
        st = sess.get(_db.Student, sid)
        code = st.student_code

    from werkzeug.serving import make_server
    server = make_server("127.0.0.1", PORT, application, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    time.sleep(0.6)

    from playwright.sync_api import sync_playwright
    ok = True
    with sync_playwright() as p:
        browser = p.chromium.launch()

        def do_login(page, username, password=pw):
            page.goto(BASE + "/login")
            page.fill("#user", username)
            page.fill("#pwd", password)
            page.click("#submitBtn")
            page.wait_for_url(lambda url: "/login" not in url, timeout=15000)
            return page

        def session(username, password=pw, width=1440):
            ctx = browser.new_context(viewport={"width": width, "height": 900},
                                      accept_downloads=True)
            return ctx, do_login(ctx.new_page(), username, password)

        # ---- 管理员：/app/minutes 全流程 ----
        ctx, page = session("f13b-admin")
        page.on("dialog", lambda d: d.accept())
        history = page.locator("section").filter(has_text="历史纪要").last
        page.goto(f"{BASE}/app/minutes?student_id={sid}")
        page.wait_for_selector("h2:has-text('历史纪要')", timeout=15000)
        history.locator(f"button:has-text('#{old_minutes}')").first.wait_for(timeout=15000)
        rec("minutes: 历史纪要列表渲染", history.locator("button").filter(
            has_text="#").count() == 1)

        history.locator(f"button:has-text('#{old_minutes}')").first.click()
        page.wait_for_url(f"**#m{old_minutes}", timeout=10000)
        page.wait_for_selector("text=执行摘要", timeout=10000)
        rec("minutes: 历史纪要点击后载入正文",
            page.locator("text=数学作业").count() >= 1,
            "hash=%s" % page.url.split("#")[-1])

        page.fill("#minutes-source", "家长：孩子最近数学作业拖延。" * 6)
        page.click("button:has-text('生成纪要')")
        page.wait_for_selector("text=已保存", timeout=20000)
        rec("minutes: 生成后标记已保存", page.locator("text=已保存").count() >= 1)
        rec("minutes: 生成结果进入历史列表",
            history.locator("button").filter(has_text="#").count() == 2,
            "rows=%d" % history.locator("button").filter(has_text="#").count())

        with page.expect_download(timeout=20000) as dl:
            page.click("button:has-text('DOCX')")
        download = dl.value
        target = Path(TMP) / "out.docx"
        download.save_as(str(target))
        rec("minutes: DOCX 下载", target.exists() and target.stat().st_size > 5000,
            "%s %d bytes" % (download.suggested_filename, target.stat().st_size))

        # 未保存提示：展开编辑区改正文后状态变为“有未保存编辑”
        page.click("text=编辑纪要文字")
        page.fill("#minutes-edit", MARKDOWN + "\n补充一段。")
        rec("minutes: 未保存编辑提示",
            page.locator("text=有未保存编辑").count() >= 1)
        page.click("button:has-text('保存编辑')")
        page.wait_for_selector("text=已保存", timeout=15000)
        rec("minutes: 保存编辑", page.locator("text=有未保存编辑").count() == 0)

        page.screenshot(path="/tmp/flash13-minutes-admin.png", full_page=True)
        page.goto(BASE + "/app/minutes")
        page.wait_for_selector("text=选择学生后查看历史纪要", timeout=10000)
        rec("minutes: 未关联学生空状态",
            page.locator("text=选择学生后查看历史纪要").count() == 1)
        ctx.close()

        # ---- 概要顾问：占位提示，无编辑器 ----
        ctx2, page2 = session("f13b-sum")
        page2.goto(f"{BASE}/app/minutes?student_id={sid}")
        page2.wait_for_selector("text=当前账号不显示纪要内容。", timeout=15000)
        rec("minutes: 概要账号占位", page2.locator("text=生成纪要").count() == 0)
        page2.screenshot(path="/tmp/flash13-minutes-summary.png")
        ctx2.close()

        # ---- 只读账号：同样占位 ----
        ctx3, page3 = session("f13b-view")
        page3.goto(f"{BASE}/app/minutes")
        page3.wait_for_selector("text=当前账号不显示纪要内容。", timeout=15000)
        rec("minutes: 只读账号占位", True)
        ctx3.close()

        # ---- 前台账号：被退回交接页 ----
        ctx4, page4 = session("f13b-front")
        page4.goto(BASE + "/app/minutes")
        page4.wait_for_url("**/app/handoff", timeout=15000)
        rec("minutes: 前台账号被退回 /app/handoff", True)
        ctx4.close()

        # ---- Prompt Lab / 内部下载页面可渲染 ----
        ctx5, page5 = session("f13b-admin")
        page5.goto(BASE + "/tools/prompt-lab")
        page5.wait_for_selector("text=Prompt Lab", timeout=15000)
        rec("prompt-lab: 页面渲染", page5.locator("#promptEditor").count() == 1)
        page5.goto(BASE + "/tools/internal")
        page5.wait_for_selector("text=内部下载", timeout=15000)
        rec("internal: 页面渲染", page5.locator("#stuPickerBtn").count() == 1)
        page5.goto(BASE + f"/students/{sid}/growth-talk")
        page5.wait_for_url(f"**/first-touch/students/{sid}", timeout=15000)
        rec("growth-talk: 旧入口 302 到 First Touch", True)
        ctx5.close()

        # ---- 顾问打开 /tools/internal（映射保存按钮是管理员权限） ----
        ctx6, page6 = session("f13b-adv")
        page6.goto(BASE + "/tools/internal")
        page6.wait_for_selector("text=内部下载", timeout=15000)
        rec("internal: 顾问可打开", True)
        page6.goto(BASE + "/tools/prompt-lab")
        page6.wait_for_selector("text=403", timeout=15000)
        rec("prompt-lab: 顾问被 403 页拦截", True)
        ctx6.close()

        browser.close()

    server.shutdown()
    ok = all(r[1] for r in RESULTS)
    print("\n%d/%d checks passed" % (sum(1 for r in RESULTS if r[1]), len(RESULTS)))
    print("student_code=%s minutes_id=%s report_id=%s" % (code, old_minutes, rid))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
