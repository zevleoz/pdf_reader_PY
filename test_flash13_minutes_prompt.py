# -*- coding: utf-8 -*-
"""Flash 13 运行时契约：解读会纪要、First Touch 报告下载、Prompt Lab。

覆盖 inventory「Flash 13 Minutes, Growth Talk and prompt tools」的 27 条规则
/ 方法绑定，以及 /app/minutes 读取的字段契约：

    /api/transcript, /api/transcript/docx
    /api/students/<id>/minutes, /api/minutes/<id> (GET/PUT/DELETE)
    /api/growth-talk/reports/<id>/download.json|pdf, /students/<sid>/growth-talk
    /api/prompt-lab/{prompt,save,iterate,run,evaluation,evaluation/download,
                     e4-mapping,e4/step1,e4/step2,e4/step3,y4-export/json}
    /transcript, /tools/transcript, /prompt-lab, /tools/prompt-lab,
    /internal, /tools/internal

全部在 tmp_path 独立 SQLite 上跑；学生、职员、纪要、报告均为合成数据。
AI 调用一律走本地 stub，`prompts/` 与 `data/` 被指到 tmp 目录。
"""
from __future__ import annotations

import io
import json
import zipfile
from datetime import date, datetime

import pytest
from flask import Flask
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

import app_utils
import db as _db
import growth_talk_store as store
from blueprints import app_shell as shell_bp
from blueprints import growth_talk as gt_bp
from blueprints import students as students_bp
from blueprints import tools as tools_bp

TRANSCRIPT = "家长：孩子最近数学作业拖延，晚上十一点还在写。" * 4
LEGACY_MARKDOWN = (
    "**一、执行摘要**\n"
    "学生近期在数学作业上出现明显拖延。\n\n"
    "**二、心力**\n"
    "- 情绪整体稳定\n"
    "- 对成绩有焦虑\n\n"
    "**三、后续行动项**\n"
    "- [ ] 家长本周记录三次作业时长\n"
)


# ---------------------------------------------------------------------------
# fixture：独立库 + 四类账号
# ---------------------------------------------------------------------------
@pytest.fixture()
def world(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path/'flash13.db'}",
                           connect_args={"check_same_thread": False})
    _db.Base.metadata.create_all(engine)
    monkeypatch.setattr(_db, "engine", engine)
    app_utils._SESSION_USER_CACHE.clear()
    app_utils._RATE_BUCKETS.clear()

    _db.ensure_locations()
    office_id = _db.list_locations()[0]["id"]
    users = {
        "admin": _db.create_user("f13-admin", "pw", "admin", display_name="总管"),
        "adv_a": _db.create_user("f13-adv-a", "pw", "advisor",
                                 advisor_name="甲顾问", display_name="甲顾问"),
        "adv_b": _db.create_user("f13-adv-b", "pw", "advisor",
                                 advisor_name="乙顾问", display_name="乙顾问"),
        "adv_sum": _db.create_user("f13-adv-sum", "pw", "advisor",
                                   advisor_name="甲顾问", display_name="甲顾问（概要）",
                                   detail_level="summary"),
        "viewer": _db.create_user("f13-viewer", "pw", "viewer", display_name="只读"),
        "front": _db.create_user("f13-front", "pw", "front", display_name="前台",
                                 office_id=office_id),
    }
    mine = _db.create_student("甲的学生", grade="10", advisor_name="甲顾问")
    other = _db.create_student("乙的学生", grade="11", advisor_name="乙顾问")

    points = [
        {"code": "001", "label": "学习动机-自我效能感", "value": "62", "type": "number"},
        {"code": "002", "label": "情绪稳定性-焦虑安详", "value": "38", "type": "number"},
        {"code": "003", "label": "人格-神经质", "value": "档位：偏高", "type": "string"},
    ]
    with Session(engine) as sess:
        rep = _db.Report(student_id=mine, report_date=date(2026, 11, 1),
                         pdf_path="r.pdf", data_json=json.dumps({"schema_124": points}))
        sess.add(rep)
        sess.commit()
        report_id = rep.id
    minutes_id = _db.add_minutes(mine, report_id, TRANSCRIPT, LEGACY_MARKDOWN)

    # First Touch 已确认报告：v1 与历史 schema 各一条
    source = store.create_source(mine, "GROWTH_TALK", "GROWTH_TALK", "会谈", "内容",
                                 purpose="MEETING")
    run = store.create_run(mine, source["id"])
    run_id = run["id"]
    good_payload = {
        "schema": "first-touch.report.v1", "reportId": str(run_id), "version": 2,
        "yuguoStudentId": "Y4-0001", "status": "CONFIRMED",
        "confirmedAt": "2026-11-20T10:00:00", "confirmedBy": {"id": "1", "name": "甲顾问"},
        "student": {"name": "甲的学生", "grade": "10", "school": "审计中学"},
        "meetingSummary": "访谈日期：2026年11月20日", "career": None,
        "interests": [], "narrative": "第一段。", "suggestions": [],
        "sources": [], "promptVersions": {"meeting": "v1"},
    }
    good_report = store.create_report(mine, run_id, json.dumps(good_payload, ensure_ascii=False),
                                      "甲顾问")
    legacy_payload = {"schema": "growth-talk.report.v0", "note": "旧版报告"}
    legacy_report = store.create_report(mine, run_id,
                                        json.dumps(legacy_payload, ensure_ascii=False),
                                        "甲顾问")

    # Prompt Lab 的文件依赖全部指到 tmp
    prompt_dir = tmp_path / "prompts"
    prompt_dir.mkdir()
    (prompt_dir / "ai_interpreter.md").write_text("原始解读 Prompt 正文", encoding="utf-8")
    versions = prompt_dir / "versions"
    versions.mkdir()
    (versions / "ai_interpreter_v1_20260820_143823.md").write_text("旧版 1", encoding="utf-8")
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setattr(tools_bp, "BASE_DIR", tmp_path)
    monkeypatch.setattr(tools_bp, "PROMPT_VERSIONS_DIR", versions)
    monkeypatch.setattr(tools_bp, "DATA_DIR", data_dir)

    app = Flask(__name__, template_folder=str(app_utils.TEMPLATE_DIR),
                static_folder=str(app_utils.BASE_DIR / "static"))
    app.secret_key = "flash13"
    app.config["TESTING"] = True
    for bp in (tools_bp.bp, students_bp.bp, gt_bp.bp, shell_bp.bp):
        app.register_blueprint(bp)
    app_utils.register_admin_context(app)
    app_utils.register_front_desk_guard(app)
    app.context_processor(lambda: {"csrf_token": app_utils.get_csrf_token})

    yield {
        "app": app, "engine": engine, "tmp": tmp_path, "prompt_dir": prompt_dir,
        "versions": versions, "data_dir": data_dir,
        "report_id": report_id, "minutes_id": minutes_id,
        "good_report": good_report["id"], "legacy_report": legacy_report["id"],
        "mine": mine, "other": other, **users,
    }
    app_utils._SESSION_USER_CACHE.clear()
    app_utils._RATE_BUCKETS.clear()
    engine.dispose()


def login(world, who):
    """按真实 session 形态登录（user_id 决定角色，DB 值同步到 session）。"""
    client = world["app"].test_client()
    if who is None:
        return client
    with client.session_transaction() as sess:
        sess["user_id"] = world[who]
        sess["role"] = {"admin": "admin", "viewer": "viewer", "front": "front"}.get(who, "advisor")
        sess["advisor_name"] = {"adv_a": "甲顾问", "adv_b": "乙顾问",
                                "adv_sum": "甲顾问"}.get(who, "")
    return client


def minutes_rows(world):
    with Session(world["engine"]) as sess:
        return sess.execute(select(_db.MeetingMinutes)).all()


def stub_ai(monkeypatch, content="AI 生成内容", tokens=11, ms=5):
    class Fake:
        def read(self):
            return json.dumps({"choices": [{"message": {"content": content}}],
                               "usage": {"total_tokens": tokens}}).encode()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(tools_bp, "urlopen_with_retry", lambda req, timeout=None: Fake())
    monkeypatch.setattr(tools_bp, "_dashscope_chat",
                        lambda messages, **kw: {"content": content, "tokens": tokens,
                                                "time_ms": ms})


def write_report_data(world, *, items=None, name="测试学生"):
    payload = {
        "student": {"name": name, "grade": "10", "gender": "女"},
        "schema_124": items if items is not None else [
            {"code": "001", "label": "学习动机-自我效能感", "value": "62", "type": "number"},
            {"code": "002", "label": "依恋关系-信任-母亲", "value": "70", "type": "number"},
        ],
    }
    (world["data_dir"] / "report_data.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return payload


# ---------------------------------------------------------------------------
# 1-5 解读会纪要 API
# ---------------------------------------------------------------------------
def test_student_minutes_list_contract(world):
    admin = login(world, "admin")
    res = admin.get(f"/api/students/{world['mine']}/minutes")
    assert res.status_code == 200
    body = res.get_json()
    assert body["ok"] is True and "restricted" not in body
    assert [m["id"] for m in body["minutes"]] == [world["minutes_id"]]
    row = body["minutes"][0]
    assert set(row) == {"id", "student_id", "report_id", "report_date", "preview",
                        "created_at", "updated_at"}
    assert row["student_id"] == world["mine"] and row["report_id"] == world["report_id"]
    assert row["report_date"] == "2026-11-01"
    assert row["preview"].startswith("**一、执行摘要**")
    assert "transcript_text" not in row and "minutes_text" not in row

    # 概要账号 / 只读账号：状态保留但内容不返回
    for who in ("adv_sum", "viewer"):
        body = login(world, who).get(f"/api/students/{world['mine']}/minutes").get_json()
        assert body["ok"] is True and body["restricted"] is True and body["minutes"] == []

    # 顾问只能看名下学生；越权 403（不是 404）
    assert login(world, "adv_b").get(
        f"/api/students/{world['mine']}/minutes").status_code == 403
    # 前台被前置守卫拦下
    assert login(world, "front").get(
        f"/api/students/{world['mine']}/minutes").status_code == 403
    assert login(world, None).get(
        f"/api/students/{world['mine']}/minutes").status_code == 401


def test_minutes_detail_contract(world):
    admin = login(world, "admin")
    body = admin.get(f"/api/minutes/{world['minutes_id']}").get_json()
    assert body["ok"] is True
    for key in ("id", "student_id", "student_name", "student_grade", "student_gender",
                "report_id", "report_date", "transcript_text", "minutes_text",
                "minutes_json", "created_at", "updated_at"):
        assert key in body, key
    assert body["student_name"] == "甲的学生"
    assert body["transcript_text"] == TRANSCRIPT
    assert admin.get("/api/minutes/999999").status_code == 404
    # 概要账号即便 id 存在也是 403，且文案明确
    res = login(world, "adv_sum").get(f"/api/minutes/{world['minutes_id']}")
    assert res.status_code == 403 and res.get_json()["error"] == "当前账号不显示纪要内容。"
    # viewer 同样 403
    assert login(world, "viewer").get(
        f"/api/minutes/{world['minutes_id']}").status_code == 403
    # 越权顾问 403
    assert login(world, "adv_b").get(
        f"/api/minutes/{world['minutes_id']}").status_code == 403
    # HEAD / OPTIONS
    head = admin.head(f"/api/minutes/{world['minutes_id']}")
    assert head.status_code == 200 and head.data == b""
    allow = admin.options(f"/api/minutes/{world['minutes_id']}").headers["Allow"]
    assert set(x.strip() for x in allow.split(",")) == {"GET", "HEAD", "OPTIONS", "PUT", "DELETE"}


def test_minutes_update_contract(world):
    admin = login(world, "admin")
    res = admin.put(f"/api/minutes/{world['minutes_id']}",
                    json={"minutes_text": "手改后的纪要", "transcript_text": TRANSCRIPT})
    assert res.status_code == 200 and res.get_json() == {"ok": True}
    body = admin.get(f"/api/minutes/{world['minutes_id']}").get_json()
    assert body["minutes_text"] == "手改后的纪要"
    assert body["minutes_json"] is None          # 手动编辑即作废结构化版本
    # 空 body 是空操作，仍返回 ok
    assert admin.put(f"/api/minutes/{world['minutes_id']}", json={}).get_json() == {"ok": True}
    # 不存在的 id 也是 200（无 404 判定）
    assert admin.put("/api/minutes/999999", json={"minutes_text": "x"}).status_code == 200
    # viewer 不得写
    assert login(world, "viewer").put(
        f"/api/minutes/{world['minutes_id']}", json={"minutes_text": "x"}).status_code == 403
    # 展示：PUT 接受任意 report_id，不校验该报告是否属于本纪要的学生
    with Session(world["engine"]) as sess:
        other_report = _db.Report(student_id=world["other"], report_date=date(2026, 11, 2),
                                  pdf_path="o.pdf", data_json="{}")
        sess.add(other_report)
        sess.commit()
        other_report_id = other_report.id
    res = admin.put(f"/api/minutes/{world['minutes_id']}", json={"report_id": other_report_id})
    assert res.status_code == 200
    body = admin.get(f"/api/minutes/{world['minutes_id']}").get_json()
    assert body["student_id"] == world["mine"] and body["report_id"] == other_report_id
    assert body["report_date"] == "2026-11-02"


def test_minutes_delete_contract(world):
    second = _db.add_minutes(world["mine"], None, "逐字稿", "纪要")
    admin = login(world, "admin")
    assert login(world, "viewer").delete(f"/api/minutes/{second}").status_code == 403
    assert login(world, "adv_b").delete(f"/api/minutes/{second}").status_code == 403
    res = admin.delete(f"/api/minutes/{second}")
    assert res.status_code == 200 and res.get_json() == {"ok": True}
    assert admin.get(f"/api/minutes/{second}").status_code == 404
    # 重复删除 / 不存在的 id 都回 ok（幂等，但没有 404 语义）
    assert admin.delete(f"/api/minutes/{second}").status_code == 200


def test_minutes_summary_account_can_write_what_it_cannot_read(world, monkeypatch):
    """概要账号读不到纪要正文，却可以改、删、并生成同一条纪要（F13-01）。"""
    stub_ai(monkeypatch, LEGACY_MARKDOWN)
    summary = login(world, "adv_sum")
    mid = world["minutes_id"]
    assert summary.get(f"/api/minutes/{mid}").status_code == 403
    generated = summary.post("/api/transcript", json={
        "transcript": TRANSCRIPT, "student_id": world["mine"]})
    assert generated.status_code == 200
    assert generated.get_json()["summary"] == LEGACY_MARKDOWN   # 正文直接回给概要账号
    put = summary.put(f"/api/minutes/{mid}", json={"minutes_text": "概要账号改写"})
    assert put.status_code == 200
    assert summary.delete(f"/api/minutes/{mid}").status_code == 200
    with Session(world["engine"]) as sess:
        remaining = [r[0].id for r in sess.execute(select(_db.MeetingMinutes)).all()]
    assert mid not in remaining


# ---------------------------------------------------------------------------
# 6 /api/transcript
# ---------------------------------------------------------------------------
def test_transcript_contract_and_persistence(world, monkeypatch):
    stub_ai(monkeypatch, LEGACY_MARKDOWN)
    admin = login(world, "admin")
    res = admin.post("/api/transcript", json={
        "transcript": TRANSCRIPT, "student_name": "手填姓名", "student_grade": "10",
        "student_gender": "女", "student_id": world["mine"], "report_id": world["report_id"],
    })
    assert res.status_code == 200
    body = res.get_json()
    assert set(body) >= {"ok", "summary", "minutes_id", "student_id", "report_id",
                         "student_name", "student_grade", "student_gender"}
    assert body["ok"] is True and body["summary"] == LEGACY_MARKDOWN
    assert body["student_id"] == world["mine"] and body["report_id"] == world["report_id"]
    rows = minutes_rows(world)
    assert len(rows) == 2
    saved = [r[0] for r in rows if r[0].id == body["minutes_id"]][0]
    assert saved.student_id == world["mine"] and saved.report_id == world["report_id"]
    assert saved.minutes_text == LEGACY_MARKDOWN
    assert saved.minutes_json is None       # v2 结构化 prompt 在本候选里是 .disabled
    assert len(saved.transcript_text) <= 50000

    # 未关联学生：返回结果但不落库
    before = len(minutes_rows(world))
    res = admin.post("/api/transcript", json={"transcript": TRANSCRIPT})
    assert res.status_code == 200 and res.get_json()["minutes_id"] is None
    assert len(minutes_rows(world)) == before

    # 输入校验
    assert admin.post("/api/transcript", json={"transcript": "太短"}).status_code == 400
    assert admin.post("/api/transcript", json={
        "transcript": TRANSCRIPT, "student_id": "abc"}).status_code == 400
    assert admin.post("/api/transcript", json={
        "transcript": TRANSCRIPT, "report_id": "abc"}).status_code == 400
    # 越权学生 / 越权报告：403 且不写入
    before = len(minutes_rows(world))
    res = login(world, "adv_b").post("/api/transcript", json={
        "transcript": TRANSCRIPT, "student_id": world["mine"]})
    assert res.status_code == 403
    res = login(world, "adv_b").post("/api/transcript", json={
        "transcript": TRANSCRIPT, "report_id": world["report_id"]})
    assert res.status_code == 403
    assert len(minutes_rows(world)) == before
    with Session(world["engine"]) as sess:
        assert sess.get(_db.MeetingMinutes, world["minutes_id"]).minutes_text == LEGACY_MARKDOWN
    # viewer 写操作 403
    assert login(world, "viewer").post(
        "/api/transcript", json={"transcript": TRANSCRIPT}).status_code == 403


def test_transcript_mixes_report_of_another_student(world, monkeypatch):
    """student_id 与 report_id 不做归属一致性校验，纪要会绑定到别的学生的报告。"""
    stub_ai(monkeypatch, LEGACY_MARKDOWN)
    with Session(world["engine"]) as sess:
        other_report = _db.Report(student_id=world["other"], report_date=date(2026, 11, 2),
                                  pdf_path="o.pdf",
                                  data_json=json.dumps({"schema_124": [
                                      {"code": "001", "label": "他人指标",
                                       "value": "99", "type": "number"}]}))
        sess.add(other_report)
        sess.commit()
        other_report_id = other_report.id
    body = login(world, "admin").post("/api/transcript", json={
        "transcript": TRANSCRIPT, "student_id": world["mine"],
        "report_id": other_report_id}).get_json()
    assert body["ok"] is True
    assert body["student_id"] == world["mine"] and body["report_id"] == other_report_id


# ---------------------------------------------------------------------------
# 7 /api/transcript/docx
# ---------------------------------------------------------------------------
def test_transcript_docx_contract(world):
    admin = login(world, "admin")
    res = admin.post("/api/transcript/docx", json={"minutes_id": world["minutes_id"]})
    assert res.status_code == 200
    assert res.mimetype == ("application/vnd.openxmlformats-officedocument"
                            ".wordprocessingml.document")
    disposition = res.headers["Content-Disposition"]
    assert disposition.startswith("attachment")
    assert "filename*=UTF-8''" in disposition
    with zipfile.ZipFile(io.BytesIO(res.data)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert "甲的学生" in xml and "执行摘要" in xml and "数学作业" in xml

    # 未落库的 legacy 模式：直接用请求体渲染
    res = admin.post("/api/transcript/docx", json={
        "summary": LEGACY_MARKDOWN, "student_name": "临时学生"})
    assert res.status_code == 200 and res.mimetype.endswith("wordprocessingml.document")
    assert admin.post("/api/transcript/docx", json={"summary": "  "}).status_code == 400
    assert admin.post("/api/transcript/docx", json={"minutes_id": 999999}).status_code == 404
    # 概要账号：带 minutes_id 时被内容闸拦下
    res = login(world, "adv_sum").post(
        "/api/transcript/docx", json={"minutes_id": world["minutes_id"]})
    assert res.status_code == 403
    # 越权顾问 403
    assert login(world, "adv_b").post(
        "/api/transcript/docx", json={"minutes_id": world["minutes_id"]}).status_code == 403
    # viewer 写操作 403
    assert login(world, "viewer").post(
        "/api/transcript/docx", json={"minutes_id": world["minutes_id"]}).status_code == 403


def test_transcript_page_and_aliases(world):
    for who, expect in (("admin", 200), ("adv_a", 200), ("viewer", 403), ("front", 403)):
        for path in ("/transcript", "/tools/transcript"):
            assert login(world, who).get(path).status_code == expect, (who, path)
    res = login(world, None).get("/transcript")
    assert res.status_code == 302 and res.headers["Location"].startswith("/login")
    html = login(world, "adv_a").get("/tools/transcript?student_id=1").get_data(as_text=True)
    assert "解读会纪要" in html and "/api/transcript" in html


# ---------------------------------------------------------------------------
# 8-10 First Touch 报告下载 + 旧工作区跳转
# ---------------------------------------------------------------------------
def test_growth_talk_json_download(world):
    admin = login(world, "admin")
    res = admin.get(f"/api/growth-talk/reports/{world['good_report']}/download.json")
    assert res.status_code == 200
    assert res.mimetype == "application/json"
    assert res.headers["Cache-Control"] == "no-store"
    disposition = res.headers["Content-Disposition"]
    assert f"first-touch-{world['good_report']}-v1.json" in disposition
    assert json.loads(res.data)["schema"] == "first-touch.report.v1"
    # 跨顾问 / viewer（概要） / 匿名
    assert login(world, "adv_b").get(
        f"/api/growth-talk/reports/{world['good_report']}/download.json").status_code == 404
    assert login(world, "viewer").get(
        f"/api/growth-talk/reports/{world['good_report']}/download.json").status_code == 403
    assert login(world, None).get(
        f"/api/growth-talk/reports/{world['good_report']}/download.json").status_code == 401


def test_growth_talk_pdf_download_and_legacy_payload(world):
    admin = login(world, "admin")
    res = admin.get(f"/api/growth-talk/reports/{world['good_report']}/download.pdf")
    assert res.status_code == 200 and res.mimetype == "application/pdf"
    assert res.data[:4] == b"%PDF"
    assert res.headers["Cache-Control"] == "no-store"
    assert "First Touch Report.pdf" in res.headers["Content-Disposition"]

    # 历史 schema：PDF 409，JSON 仍可下载
    res = admin.get(f"/api/growth-talk/reports/{world['legacy_report']}/download.pdf")
    assert res.status_code == 409
    assert res.get_json()["error"] == "历史原始报告不支持 PDF 导出"
    assert admin.get(
        f"/api/growth-talk/reports/{world['legacy_report']}/download.json").status_code == 200
    # 不存在 / 未确认
    assert admin.get("/api/growth-talk/reports/999999/download.pdf").status_code == 404
    assert admin.get("/api/growth-talk/reports/999999/download.json").status_code == 404


def test_growth_talk_workspace_redirect(world):
    res = login(world, "adv_a").get(f"/students/{world['mine']}/growth-talk")
    assert res.status_code == 302
    assert res.headers["Location"] == f"/first-touch/students/{world['mine']}"
    assert login(world, "adv_b").get(
        f"/students/{world['mine']}/growth-talk").status_code == 404
    assert login(world, "viewer").get(
        f"/students/{world['mine']}/growth-talk").status_code == 403
    assert login(world, None).get(
        f"/students/{world['mine']}/growth-talk").status_code == 302


# ---------------------------------------------------------------------------
# 11-13 Prompt Lab：prompt 读写与迭代
# ---------------------------------------------------------------------------
def test_prompt_get_and_save(world):
    admin = login(world, "admin")
    assert admin.get("/api/prompt-lab/prompt").get_json() == {
        "ok": True, "prompt": "原始解读 Prompt 正文"}
    assert admin.post("/api/prompt-lab/save", json={"prompt": "  "}).status_code == 400
    res = admin.post("/api/prompt-lab/save", json={"prompt": "新 Prompt 正文"})
    assert res.status_code == 200 and res.get_json() == {"ok": True}
    assert (world["prompt_dir"] / "ai_interpreter.md").read_text(encoding="utf-8") == "新 Prompt 正文"
    # 保存前先把旧版本归档
    backups = list(world["versions"].glob("ai_interpreter_v*.md"))
    assert any(p.read_text(encoding="utf-8") == "原始解读 Prompt 正文" for p in backups)


def test_prompt_iterate_writes_live_prompt(world, monkeypatch):
    stub_ai(monkeypatch, "AI 改写后的 Prompt")
    admin = login(world, "admin")
    assert admin.post("/api/prompt-lab/iterate", json={"feedback": "  "}).status_code == 400
    res = admin.post("/api/prompt-lab/iterate", json={
        "feedback": "太笼统", "rating": 2, "last_output": "上一版输出"})
    assert res.status_code == 200
    body = res.get_json()
    assert body["ok"] is True and body["new_prompt"] == "AI 改写后的 Prompt"
    assert body["old_prompt"] == "原始解读 Prompt 正文"
    assert isinstance(body["version"], int) and "diff" in body
    # 迭代直接把结果写进线上 prompt，没有确认步骤
    assert (world["prompt_dir"] / "ai_interpreter.md").read_text(
        encoding="utf-8") == "AI 改写后的 Prompt"


def test_prompt_iterate_version_number_collides_with_existing_backups(world, monkeypatch):
    """版本号解析把旧备份文件名当成序号，得到的数字失去意义（F13-04）。"""
    monkeypatch.setattr(tools_bp, "PROMPT_VERSIONS_DIR", world["versions"])
    (world["versions"] / "ai_interpreter_v1_20260820_143823.md").unlink()
    (world["versions"] / "ai_interpreter_v120260820143824_20260824_203621.md").write_text(
        "旧", encoding="utf-8")
    (world["versions"] / "ai_interpreter_v_manual_backup_20260914.md").write_text(
        "旧", encoding="utf-8")
    assert tools_bp._get_next_prompt_version() == 12026082014382420260824203622


# ---------------------------------------------------------------------------
# 14-17 Prompt Lab：run / evaluation / export
# ---------------------------------------------------------------------------
def test_prompt_run_requires_report_data_and_calls_model(world, monkeypatch):
    admin = login(world, "admin")
    res = admin.post("/api/prompt-lab/run", json={"message": "解读"})
    assert res.status_code == 400
    assert "report_data.json" in res.get_json()["error"]

    write_report_data(world)
    stub_ai(monkeypatch, "完整解读正文", tokens=42, ms=1234)
    body = admin.post("/api/prompt-lab/run", json={"message": "解读"}).get_json()
    assert body["ok"] is True and body["reply"] == "完整解读正文"
    assert body["tokens"] == 42 and isinstance(body["time_ms"], int)


def test_prompt_evaluation_and_download(world):
    admin = login(world, "admin")
    assert admin.get("/api/prompt-lab/evaluation").status_code == 400
    write_report_data(world)
    body = admin.get("/api/prompt-lab/evaluation").get_json()
    assert body["ok"] is True and body["mapping_total"] == len(body["items"])
    assert body["student"]["name"] == "测试学生"
    assert set(body["data_bias_options"]) == {"正常", "高估", "低估"}
    assert isinstance(body["per_code_eval_options"], dict)

    res = admin.post("/api/prompt-lab/evaluation/download",
                     json={"items": body["items"], "include_raw": True,
                           "interpretation": "解读"})
    assert res.status_code == 200 and res.mimetype == "text/markdown"
    assert res.headers["Content-Disposition"].startswith("attachment")
    assert ".md" in res.headers["Content-Disposition"]
    text = res.data.decode("utf-8")
    assert "测试学生" in text and "解读" in text


def test_prompt_y4_export_json(world):
    admin = login(world, "admin")
    write_report_data(world)
    res = admin.post("/api/prompt-lab/y4-export/json",
                     json={"items": [{"code": "001", "label": "学习动机-自我效能感",
                                      "raw_value": "62", "dimension": "心力"}],
                           "interpretation": "解读正文"})
    assert res.status_code == 200
    body = res.get_json()
    assert body["ok"] is True
    assert body["filename"].endswith(".json") and "测试学生" in body["filename"]
    assert isinstance(body["json"], (dict, str))


# ---------------------------------------------------------------------------
# 18-22 Prompt Lab：E4 流水线
# ---------------------------------------------------------------------------
def test_e4_mapping_get_and_save(world):
    admin, adv = login(world, "admin"), login(world, "adv_a")
    body = adv.get("/api/prompt-lab/e4-mapping").get_json()
    assert body["ok"] is True and body["mapping"] == {}
    assert set(body["dims"]) == {"E1", "E2", "E3", "E4"} and body["subcats"]["E1"]
    # 顾问可读不可写；viewer 不可读
    assert adv.post("/api/prompt-lab/e4-mapping", json={"entries": []}).status_code == 403
    assert login(world, "viewer").get("/api/prompt-lab/e4-mapping").status_code == 403

    res = admin.post("/api/prompt-lab/e4-mapping", json={"entries": [
        {"code": "001", "e4_dims": [{"e4_dim": "E1", "e4_sub": "学习信心"},
                                    {"e4_dim": "E3", "e4_sub": ""}]},
        {"code": "002", "e4_dims": []},
    ]})
    assert res.status_code == 200
    saved = res.get_json()["mapping"]
    assert saved["001"] == [{"e4_dim": "E1", "e4_sub": "学习信心"},
                            {"e4_dim": "E3", "e4_sub": ""}]
    assert "002" not in saved
    assert admin.get("/api/prompt-lab/e4-mapping").get_json()["mapping"] == saved
    # 维度校验
    res = admin.post("/api/prompt-lab/e4-mapping", json={"entries": [
        {"code": "001", "e4_dims": [{"e4_dim": "E9"}]}]})
    assert res.status_code == 400 and "未知 E4 维度" in res.get_json()["error"]


def test_e4_step1_groups_by_framework(world):
    admin = login(world, "admin")
    body = admin.post("/api/prompt-lab/e4/step1", json={"items": [
        {"code": "001", "label": "学习动机-自我效能感", "raw_value": "62",
         "eval_value": "较好", "dimension": "心力"},
        {"code": "002", "label": "依恋关系-信任-母亲", "raw_value": "70",
         "eval_value": "高", "dimension": "心力"},
        {"code": "999", "label": "框架外指标", "raw_value": "1", "dimension": "心力"},
    ]}).get_json()
    assert body["ok"] is True
    assert set(body["group_counts"]) == {"E1", "E2", "E3", "E4"}
    assert body["group_counts"]["E1"] >= 2
    assert body["unmapped_count"] == 1 and len(body["other_lines"]) == 1
    assert all("lines" in g and "q" in g for g in body["groups"])
    assert "list_placement" in body
    # 空输入不报错
    empty = admin.post("/api/prompt-lab/e4/step1", json={"items": []}).get_json()
    assert empty["ok"] is True and empty["unmapped_count"] == 0


def test_e4_step2_model_call_and_failure(world, monkeypatch):
    admin = login(world, "admin")
    stub_ai(monkeypatch, "## 心力\n分析正文")
    body = admin.post("/api/prompt-lab/e4/step2", json={"groups": [
        {"dim": "E1", "q": "问题一", "lines": ["一行数据"], "verdict": None}],
        "other_lines": []}).get_json()
    assert body["ok"] is True and body["full_analysis"] and body["stats"]
    assert set(body["analyses"]) >= {"E1", "E4"}

    def boom(messages, **kw):
        raise RuntimeError("provider down")
    monkeypatch.setattr(tools_bp, "_dashscope_chat", boom)
    res = admin.post("/api/prompt-lab/e4/step2", json={"groups": [
        {"dim": "E1", "q": "问题一", "lines": ["一行数据"]}]})
    body = res.get_json()
    assert res.status_code == 200 and body["ok"] is False
    assert body["failed"] == ["ALL"] and "provider down" in body["error"]

    # 没有数据行：不调用模型，直接回（无数据）
    monkeypatch.setattr(tools_bp, "_dashscope_chat",
                        lambda *a, **k: pytest.fail("不应调用模型"))
    body = admin.post("/api/prompt-lab/e4/step2", json={"groups": []}).get_json()
    assert body["ok"] is True and body["analyses"]["E1"] == "（无数据）"


def test_e4_step3_returns_assembled_protocol(world, monkeypatch):
    admin = login(world, "admin")
    stub_ai(monkeypatch, "总览段正文")
    body = admin.post("/api/prompt-lab/e4/step3", json={
        "items": [{"code": "001", "label": "学习动机-自我效能感", "raw_value": "62",
                   "eval_value": "较好", "dimension": "心力"}],
        "include_raw": False, "analyses": {"E1": "分析"},
        "full_analysis": "综合分析", "interpretation": "旧解读"}).get_json()
    assert body["ok"] is True
    assert "content_md" in body and body["content_md"]
    assert body["student_name"] is not None
    assert body["list_placement"]
    assert body["stats"]["model"]


# ---------------------------------------------------------------------------
# 23-27 Prompt Lab 页面与角色矩阵
# ---------------------------------------------------------------------------
def test_prompt_lab_pages_and_role_matrix(world):
    for path in ("/prompt-lab", "/tools/prompt-lab"):
        assert login(world, "admin").get(path).status_code == 200
        assert login(world, "adv_a").get(path).status_code == 403
        assert login(world, "viewer").get(path).status_code == 403
    html = login(world, "admin").get("/tools/prompt-lab").get_data(as_text=True)
    assert "Prompt Lab" in html and "/api/prompt-lab/save" in html

    for path in ("/internal", "/tools/internal"):
        for who in ("admin", "adv_a"):
            assert login(world, who).get(path).status_code == 200, (who, path)
        assert login(world, "viewer").get(path).status_code == 403

    admin_only = [
        ("post", "/api/prompt-lab/save", {"prompt": "x"}),
        ("post", "/api/prompt-lab/iterate", {"feedback": "x"}),
        ("post", "/api/prompt-lab/run", {}),
        ("get", "/api/prompt-lab/prompt", None),
        ("get", "/api/prompt-lab/evaluation", None),
        ("post", "/api/prompt-lab/evaluation/download", {"items": []}),
        ("post", "/api/prompt-lab/e4/step1", {"items": []}),
        ("post", "/api/prompt-lab/e4/step2", {"groups": []}),
        ("post", "/api/prompt-lab/e4/step3", {"items": []}),
        ("post", "/api/prompt-lab/y4-export/json", {"items": []}),
        ("post", "/api/prompt-lab/e4-mapping", {"entries": []}),
    ]
    adv, viewer, anon = login(world, "adv_a"), login(world, "viewer"), login(world, None)
    for who, client in (("adv", adv), ("viewer", viewer)):
        for method, path, body in admin_only:
            kwargs = {"json": body} if body is not None else {}
            assert getattr(client, method)(path, **kwargs).status_code == 403, (who, path)
    for method, path, body in admin_only:
        kwargs = {"json": body} if body is not None else {}
        assert getattr(anon, method)(path, **kwargs).status_code == 401, path
    # 前台账号被前置守卫整段拦下
    for method, path, body in admin_only:
        kwargs = {"json": body} if body is not None else {}
        assert getattr(login(world, "front"), method)(path, **kwargs).status_code == 403


def test_app_minutes_shell_is_served(world):
    for who, expect in (("admin", 200), ("adv_a", 200), ("viewer", 200), ("front", 200)):
        res = login(world, who).get("/app/minutes")
        assert res.status_code == expect, who
        assert "app-boot" in res.get_data(as_text=True) or "<div id=" in res.get_data(as_text=True)
    res = login(world, None).get("/app/minutes")
    assert res.status_code == 302 and res.headers["Location"].startswith("/login")


def test_prompt_lab_malformed_bodies_fall_through_as_500(world):
    """畸形 JSON 体不走 400：处理器直接抛异常，部署里由 500 处理器收尾。"""
    admin = login(world, "admin")
    with pytest.raises(AttributeError):
        admin.post("/api/prompt-lab/e4-mapping", json={"entries": "abc"})
    with pytest.raises(AttributeError):
        admin.post("/api/prompt-lab/save", json=[])
    with pytest.raises(AttributeError):
        admin.post("/api/prompt-lab/iterate", json=[])
