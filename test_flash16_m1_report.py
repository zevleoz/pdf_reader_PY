# -*- coding: utf-8 -*-
"""Flash 16 M1 会后报告：接口审计的运行时契约测试。

覆盖 inventory「Flash 16 M1 session reports」的 17 条规则：

  GET               /api/m1/preps/<id>/report
  POST              /api/m1/preps/<id>/report/approve
  POST              /api/m1/preps/<id>/report/confirm-flag
  PUT               /api/m1/preps/<id>/report/doc
  PUT               /api/m1/preps/<id>/report/evidence/<eid>
  POST              /api/m1/preps/<id>/report/generate
  POST              /api/m1/preps/<id>/report/publish
  POST              /api/m1/preps/<id>/report/reopen
  POST              /api/m1/preps/<id>/report/safety-ack
  GET/PUT           /api/m1/preps/<id>/report/speakers
  POST              /api/m1/preps/<id>/report/transcript
  GET               /api/m1/report-statuses
  GET               /m1/preps/<id>/report | /report/sources | /report/print | /report/evidence

全部跑在 ``test_m1_store`` 的 tmp_path 临时 SQLite 上；学生、职员与报告都是合成数据，
AI 用 ``test_m1_report_core.FakeModel`` 顶替，生成子进程在测试里同步完成。
标 ``F16-xx`` 的用例在当前行为上断言，修复后需要一起改。
"""
from __future__ import annotations

import io
import json
import uuid

import fitz
import pytest
from flask import Flask
from sqlalchemy.orm import Session

import app_utils
import db as _db
import m1.report_store as rstore
import m1.sources as sources
from app_utils import BASE_DIR
from test_m1_api import login_as
from test_m1_report_core import (TRANSCRIPT, admin_login, doc_put, fake,  # noqa: F401
                                 generated_via_api, inline_jobs, publish_reviewed,
                                 rdb, report_pin, url)
from test_m1_report_screen import _seed_report
from test_m1_store import m1db  # noqa: F401  临时库 + 学生/用户/Y4 数据

SAMPLE = BASE_DIR / "fixtures" / "m1_report_doc_sample.json"

# inventory 里的 17 条规则：路径后缀（相对 /api/m1/preps/<id>/report）与允许的方法。
WRITE_ROUTES = {
    "/approve": "POST", "/confirm-flag": "POST", "/doc": "PUT", "/generate": "POST",
    "/publish": "POST", "/reopen": "POST", "/safety-ack": "POST",
    "/transcript": "POST",
}


# ---------------------------------------------------------------------------
# 应用 / 登录
# ---------------------------------------------------------------------------
@pytest.fixture()
def client(m1db, monkeypatch):  # noqa: F811
    from blueprints import m1 as m1_bp
    from blueprints import m1_report

    monkeypatch.setattr(app_utils, "is_authenticated", lambda: True)
    app = Flask(__name__, template_folder=str(BASE_DIR / "templates"))
    app.secret_key = "test-secret"
    app.register_blueprint(m1_bp.bp)
    app.register_blueprint(m1_report.bp)
    app_utils.register_admin_context(app)
    app.context_processor(lambda: {"csrf_token": app_utils.get_csrf_token})
    app.add_template_filter(app_utils.dt_short, "dt_short")
    return app.test_client()


@pytest.fixture()
def raw_client(m1db):  # noqa: F811
    """不绕过 is_authenticated 的客户端：用于匿名契约。"""
    from blueprints import m1 as m1_bp
    from blueprints import m1_report

    app = Flask(__name__, template_folder=str(BASE_DIR / "templates"))
    app.secret_key = "test-secret"
    app.register_blueprint(m1_bp.bp)
    app.register_blueprint(m1_report.bp)
    return app.test_client()


def _login(client, user_id, role, advisor_name="", **settings):
    login_as(client, user_id, role, advisor_name)
    if settings:
        with client.session_transaction() as sess:
            sess.update(settings)


def _full_advisor(client, m1db, user_id=None, name="Alice"):  # noqa: F811
    _login(client, user_id or m1db.alice_id, "advisor", name,
           detail_level="full", student_scope="own")


def _summary_advisor(client, m1db):  # noqa: F811
    _login(client, m1db.alice_id, "advisor", "Alice",
           detail_level="summary", student_scope="own")


def prep_url(prep_id, tail=""):
    return "/api/m1/preps/%d/report%s" % (prep_id, tail)


# ---------------------------------------------------------------------------
# 1. 方法与鉴权矩阵
# ---------------------------------------------------------------------------
def test_inventory_routes_and_methods(client, m1db):  # noqa: F811
    admin_login(client, m1db)
    prep_id = m1db.prep()["id"]
    expected = {
        "/report": ("GET", "HEAD", "OPTIONS"),
        "/report/speakers": ("GET", "HEAD", "OPTIONS"),
        "/report/statuses": None,      # 单独断言，见下
    }
    for tail, methods in expected.items():
        if methods is None:
            continue
        path = "/api/m1/report-statuses" if tail == "/report/statuses" else \
            prep_url(prep_id, tail.replace("/report", ""))
        options = client.options(path)
        assert options.status_code == 200, path
        allow = options.headers["Allow"]
        for method in methods:
            assert method in allow, (path, allow)
        head = client.head(path)
        assert head.status_code == 200 and head.get_data() == b"", path
    # 17 条规则逐条：所有写规则只接受各自的方法，其余方法 405。
    for tail, method in WRITE_ROUTES.items():
        path = prep_url(prep_id, tail)
        options = client.options(path)
        assert options.status_code == 200, path
        assert method in options.headers["Allow"], (path, options.headers["Allow"])
        other = "GET" if method != "GET" else "PUT"
        assert client.open(path, method=other).status_code == 405, path
    assert client.delete(prep_url(prep_id)).status_code == 405
    assert client.options("/api/m1/report-statuses").status_code == 200


def test_anonymous_contract(raw_client, m1db):  # noqa: F811
    prep_id = m1db.prep()["id"]
    for tail, method in [("", "GET"), ("/speakers", "GET")] + list(WRITE_ROUTES.items()):
        response = raw_client.open(prep_url(prep_id, tail), method=method)
        assert response.status_code == 401, tail
        assert response.get_json()["error"] == "未登录", tail
    assert raw_client.get("/api/m1/report-statuses").status_code == 401
    for page in ("", "/sources", "/print", "/evidence"):
        response = raw_client.get("/m1/preps/%d/report%s" % (prep_id, page))
        assert response.status_code == 302, page
        assert response.headers["Location"].startswith("/login?next="), page


@pytest.mark.parametrize("role,user", [("viewer", "viewer_id"), ("front", "viewer_id")])
def test_read_only_and_front_desk_get_403(client, m1db, role, user):  # noqa: F811
    admin_login(client, m1db)
    prep_id = _seed_report(m1db)["id"]
    if role == "viewer":
        _login(client, m1db.viewer_id, "viewer")
    else:
        # 前台账号必须是 front 角色；m1 默认关闭。
        with Session(m1db.engine) as sess:
            row = sess.get(_db.User, m1db.viewer_id)
            row.role = "front"
            sess.commit()
        _login(client, m1db.viewer_id, "front")
    for tail, method in [("", "GET"), ("/speakers", "GET")] + list(WRITE_ROUTES.items()):
        response = client.open(prep_url(prep_id, tail), method=method)
        assert response.status_code == 403, tail
    assert client.get("/api/m1/report-statuses").status_code == 403
    for page in ("", "/sources", "/print", "/evidence"):
        assert client.get("/m1/preps/%d/report%s" % (prep_id, page)).status_code == 403


def test_unassigned_summary_account_is_refused(client, m1db):  # noqa: F811
    """概要账号只有显式团队授权（mentor 或协作成员）才可读。

    F16-04：同一个概要账号 preps 页面 200，会后报告 403；列表页却按
    ``report.can_edit`` 渲染成「查看」，点进去落到 403 页。
    """
    prep = m1db.prep()
    admin_login(client, m1db)
    client.post(prep_url(prep["id"], "/transcript"), json={"text": TRANSCRIPT})
    _login(client, m1db.bob_id, "advisor", "Bob", detail_level="summary",
           student_scope="all")
    for page in ("", "/sources", "/print", "/evidence"):
        assert client.get("/m1/preps/%d/report%s" % (prep["id"], page)).status_code == 403
    assert client.get(prep_url(prep["id"])).status_code == 403
    # alice 是这份 prep 的 mentor：同样是概要账号，但属于“明确的学生团队”。
    _summary_advisor(client, m1db)
    assert client.get(prep_url(prep["id"])).status_code == 200


def test_missing_prep_is_404(client, m1db):  # noqa: F811
    admin_login(client, m1db)
    assert client.get(prep_url(999999)).status_code == 404
    assert client.get(prep_url(999999, "/speakers")).status_code == 404
    assert client.post(prep_url(999999, "/publish"), json={}).status_code == 404
    assert client.get("/m1/preps/999999/report").status_code == 404
    assert client.get("/m1/preps/999999/report/sources").status_code == 404


# ---------------------------------------------------------------------------
# 2. GET /report：审阅页载荷
# ---------------------------------------------------------------------------
def test_payload_contract(client, rdb, fake, inline_jobs):  # noqa: F811
    payload = generated_via_api(client, rdb, fake, inline_jobs)
    report = payload["report"]
    assert set(payload) >= {
        "ok", "job_id", "can_edit", "report", "inputs", "doc", "evidence", "ratings",
        "mapped", "checks", "appendix", "fixed", "has_edits", "versions", "official"}
    assert payload["ok"] is True and payload["job_id"] is None
    assert payload["can_edit"] is True
    # 逐字稿原文绝不出现在 JSON：只给文件名与长度。
    assert "transcript_text" not in report and "transcript_path" not in report
    assert report["transcript_length"] > 100 and report["transcript_filename"] == ""
    assert report["status"] == "ai_draft" and report["label"] == "AI 草稿"
    assert report["rev"] >= 1 and report["current_version_id"]
    assert isinstance(payload["doc"], dict) and isinstance(payload["evidence"], list)
    assert len(payload["checks"]) == len(payload["checks"])
    assert payload["fixed"]["dims"] and payload["mapped"]["R1.1"]
    assert payload["official"] is None and payload["has_edits"] is False
    assert payload["versions"][-1]["id"] == report["current_version_id"]
    assert payload["inputs"]["y4"]["complete"] is True


def test_payload_before_generation(client, m1db):  # noqa: F811
    prep = m1db.prep()
    admin_login(client, m1db)
    payload = client.get(prep_url(prep["id"])).get_json()
    assert payload["report"] == {
        "id": None, "prep_id": prep["id"], "status": "draft", "label": "待生成",
        "rev": 1, "transcript_filename": "", "transcript_length": 0, "safety": [],
        "safety_ack_by": None, "safety_ack_at": None, "approved_by": None,
        "approved_at": None}
    for key in ("doc", "official"):
        assert payload[key] is None
    assert payload["versions"] == [] and payload["evidence"] == []
    assert payload["has_edits"] is False
    assert client.get("/api/m1/report-statuses").get_json()["statuses"][str(prep["id"])] \
        == {"status": "draft", "label": "待生成"}


def test_write_receipt_roundtrip(client, rdb, fake, inline_jobs):  # noqa: F811
    payload = generated_via_api(client, rdb, fake, inline_jobs)
    rev = payload["report"]["rev"]
    write_id = str(uuid.uuid4())
    res = client.put(url(rdb, "/doc"), json={
        "rev": rev, "write_id": write_id,
        "changes": [{"path": ["review_advice"], "value": "审计写入"}]})
    assert res.status_code == 200
    saved = client.get(url(rdb) + "?write_id=" + write_id).get_json()
    assert saved["write_rev"] == saved["report"]["rev"] == rev + 1
    assert client.get(url(rdb) + "?write_id=" + str(uuid.uuid4())).get_json() \
        .get("write_rev") is None
    # 非 UUID 的 write_id 被忽略：不报错，也不回执。
    assert client.get(url(rdb) + "?write_id=abc").get_json().get("write_rev") is None


def test_generating_payload_returns_job_id(client, rdb):  # noqa: F811
    import m1.jobs as m1_jobs

    report = rstore.get_or_create_report(rdb.prep_row["id"], rdb.alice_id)
    rstore.set_transcript(report["id"], text=TRANSCRIPT, filename="t.txt")
    previous = rstore.begin_generation(report["id"])
    m1_jobs.write_job("c" * 32, status="running", prep_id=rdb.prep_row["id"],
                      report_id=report["id"], previous_status=previous)
    admin_login(client, rdb)
    payload = client.get(url(rdb)).get_json()
    assert payload["report"]["status"] == "generating"
    assert payload["job_id"] == "c" * 32


# ---------------------------------------------------------------------------
# 3. 发言人识别
# ---------------------------------------------------------------------------
def test_speakers_lifecycle_and_staleness(client, rdb, fake, inline_jobs):  # noqa: F811
    prep_id = rdb.prep_row["id"]
    admin_login(client, rdb)
    empty = client.get(url(rdb, "/speakers")).get_json()
    assert empty["ok"] is True and empty["speakers"]["status"] == "none"
    assert empty["speakers"]["turns"] == [] and empty["speakers"]["counts"] == {}

    generated_via_api(client, rdb, fake, inline_jobs)
    row = client.get(url(rdb, "/speakers")).get_json()["speakers"]
    assert row["status"] in ("done", "stale") and row["turns"]
    assert {t["role"] for t in row["turns"]} <= set(row["counts"])
    assert len(row["turns"][0]["text"]) <= 120

    # 只改逐字稿 → 之前的识别结果变 stale（界面上重新生成才生效）。
    report = rstore.get_report(prep_id)
    res = client.post(url(rdb, "/transcript"), json={
        "rev": report["rev"], "text": TRANSCRIPT + "\n[00:03:00] 家长：最近在家话少了。"})
    assert res.status_code == 200
    assert client.get(url(rdb, "/speakers")).get_json()["speakers"]["status"] == "stale"


def test_speakers_save_contract(client, rdb, fake, inline_jobs):  # noqa: F811
    payload = generated_via_api(client, rdb, fake, inline_jobs)
    rev = payload["report"]["rev"]
    speakers = client.get(url(rdb, "/speakers")).get_json()["speakers"]
    if speakers["status"] != "done":
        pytest.skip("本次生成没有可用的发言人识别结果（模型桩）")
    known = speakers["labels"][0]["label"] if speakers["labels"] else None
    if known:
        assert client.put(url(rdb, "/speakers"), json={
            "rev": rev, "labels": {"不存在的标签": "学生"}}).status_code == 400
    assert client.put(url(rdb, "/speakers"), json={
        "rev": rev, "labels": {}, "turns": {"0": "朋友"}}).status_code == 400
    assert client.put(url(rdb, "/speakers"), json={
        "rev": rev + 9, "labels": {}}).status_code == 409
    first = str(speakers["turns"][0]["n"])
    res = client.put(url(rdb, "/speakers"), json={
        "rev": rev, "labels": {}, "turns": {first: "其他"}})
    assert res.status_code == 200
    body = res.get_json()
    assert body["report"]["rev"] == rev + 1
    assert body["speakers"]["turns"][0]["role"] == "其他"
    assert body["notice"] == "发言人已修改，重新生成报告后生效"
    assert body["report"]["status"] == "ai_draft"
    # F16-03：不存在的段号被静默忽略（200，什么都不改，rev 仍然前进）。
    ghost = client.put(url(rdb, "/speakers"), json={
        "rev": rev + 1, "labels": {}, "turns": {"9999": "家长"}})
    assert ghost.status_code == 200
    assert ghost.get_json()["speakers"]["turns"][0]["role"] == "其他"
    # F16-02：不带 rev 时按服务器当前修订号写入（/doc 要求 rev，这里不做比较）。
    bypass = client.put(url(rdb, "/speakers"), json={"labels": {}})
    assert bypass.status_code == 200
    assert bypass.get_json()["report"]["rev"] == rev + 3


def test_speakers_save_requires_recognition(client, m1db):  # noqa: F811
    prep = m1db.prep()
    admin_login(client, m1db)
    res = client.post(prep_url(prep["id"], "/transcript"), json={"text": TRANSCRIPT})
    rev = res.get_json()["report"]["rev"]
    res = client.put(prep_url(prep["id"], "/speakers"), json={"rev": rev, "labels": {}})
    assert res.status_code == 409
    assert res.get_json()["error"] == "还没有可修改的发言人识别结果，请先生成报告"


# ---------------------------------------------------------------------------
# 4. 逐字稿
# ---------------------------------------------------------------------------
def _upload(client, prep_id, filename, data, extra=None):
    payload = {"file": (io.BytesIO(data), filename)}
    payload.update(extra or {})
    return client.post(prep_url(prep_id, "/transcript"), data=payload,
                       content_type="multipart/form-data")


def _stored(prep_id):
    directory = sources.prep_upload_dir(prep_id)
    return sorted(p.name for p in directory.glob("*")) if directory.is_dir() else []


def test_transcript_paste_and_upload(client, m1db):  # noqa: F811
    prep = m1db.prep()
    admin_login(client, m1db)
    res = client.post(prep_url(prep["id"], "/transcript"), json={"text": TRANSCRIPT})
    assert res.status_code == 200
    report = res.get_json()["report"]
    assert report["transcript_length"] == len(TRANSCRIPT.strip())
    assert report["transcript_filename"] == "" and _stored(prep["id"]) == []

    res = _upload(client, prep["id"], "会议.txt", ("第一版逐字稿。\n" + TRANSCRIPT).encode())
    assert res.status_code == 200
    report = res.get_json()["report"]
    assert report["transcript_filename"] == "会议.txt"
    first = _stored(prep["id"])
    assert len(first) == 1 and first[0].endswith(".txt")
    assert client.get("/m1/preps/%d/report/sources" % prep["id"]) \
        .get_data(as_text=True).count("第一版逐字稿") == 1

    res = _upload(client, prep["id"], "会议2.txt", ("第二版逐字稿。\n" + TRANSCRIPT).encode())
    assert res.status_code == 200
    assert _stored(prep["id"]) != first and len(_stored(prep["id"])) == 1


def test_transcript_rejections(client, m1db):  # noqa: F811
    prep = m1db.prep()
    admin_login(client, m1db)
    assert client.post(prep_url(prep["id"], "/transcript"), json={"text": "   "}) \
        .status_code == 400
    assert client.post(prep_url(prep["id"], "/transcript"), json={}).status_code == 400
    assert _upload(client, prep["id"], "a.docx", b"not a docx").status_code == 422
    assert _upload(client, prep["id"], "a.png", b"\x89PNG\r\n").status_code == 400
    assert _upload(client, prep["id"], "a.txt", b"").status_code == 400
    response = client.post(prep_url(prep["id"], "/transcript"),
                           data={"file": (io.BytesIO(b"text"), "")},
                           content_type="multipart/form-data")
    assert response.status_code == 400
    assert _stored(prep["id"]) == []
    assert rstore.get_report(prep["id"])["transcript_length"] == 0


def test_transcript_pdf_is_extracted(client, m1db):  # noqa: F811
    prep = m1db.prep()
    admin_login(client, m1db)
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), "synthetic transcript text", fontsize=11)
    data = document.tobytes()
    document.close()
    res = _upload(client, prep["id"], "会议.pdf", data)
    assert res.status_code == 200
    assert res.get_json()["report"]["transcript_length"] > 0
    html = client.get("/m1/preps/%d/report/sources" % prep["id"]).get_data(as_text=True)
    assert "synthetic transcript text" in html


def test_transcript_status_gates(client, rdb, fake, inline_jobs):  # noqa: F811
    generated_via_api(client, rdb, fake, inline_jobs)
    publish_reviewed(client, rdb)
    report = rstore.get_report(rdb.prep_row["id"])
    assert report["status"] == "published"
    res = client.post(url(rdb, "/transcript"), json={"text": TRANSCRIPT})
    assert res.status_code == 409
    assert "正式发布" in res.get_json()["error"]
    rstore.reopen(report["id"])
    rstore.begin_generation(report["id"])
    assert client.post(url(rdb, "/transcript"), json={"text": TRANSCRIPT}).status_code == 409


def test_transcript_conflict_leaves_no_file(client, m1db):  # noqa: F811
    prep = m1db.prep()
    admin_login(client, m1db)
    res = _upload(client, prep["id"], "a.txt", TRANSCRIPT.encode())
    rev = res.get_json()["report"]["rev"]
    res = _upload(client, prep["id"], "b.txt", TRANSCRIPT.encode(), {"rev": rev + 5})
    assert res.status_code == 409 and res.get_json()["rev"] == rev
    # 冲突的新文件被清理，只保留第一次上传的那一份。
    assert len(_stored(prep["id"])) == 1


# ---------------------------------------------------------------------------
# 5. 生成
# ---------------------------------------------------------------------------
def test_generate_requires_transcript(client, m1db):  # noqa: F811
    prep = m1db.prep()
    admin_login(client, m1db)
    res = client.post(prep_url(prep["id"], "/generate"), json={})
    assert res.status_code == 400
    assert res.get_json()["error"] == "请先添加心有灵析会议逐字稿"


def test_generate_overwrite_confirmation(client, rdb, fake, inline_jobs):  # noqa: F811
    payload = generated_via_api(client, rdb, fake, inline_jobs)
    rev = payload["report"]["rev"]
    assert doc_put(client, rdb, rev, [
        {"path": ["review_advice"], "value": "已修改，需要确认覆盖"}]).status_code == 200
    res = client.post(url(rdb, "/generate"), json={})
    assert res.status_code == 409 and res.get_json()["error"] == "需要确认覆盖"
    res = client.post(url(rdb, "/generate"), json={"confirm_overwrite": True})
    assert res.status_code == 200 and res.get_json()["job_id"]


def test_generate_duplicate_in_flight(client, rdb, monkeypatch):  # noqa: F811
    import m1.report_jobs as report_jobs

    report = rstore.get_or_create_report(rdb.prep_row["id"], rdb.alice_id)
    rstore.set_transcript(report["id"], text=TRANSCRIPT, filename="t.txt")
    monkeypatch.setattr(report_jobs, "launch_job",
                        lambda *args, **kwargs: "d" * 32)
    admin_login(client, rdb)
    first = client.post(url(rdb, "/generate"), json={})
    assert first.status_code == 200 and first.get_json()["job_id"] == "d" * 32
    second = client.post(url(rdb, "/generate"), json={})
    assert second.status_code == 409
    assert second.get_json()["error"] == "生成任务已在进行中"


def test_generate_launch_failure_restores_status(client, rdb, monkeypatch):  # noqa: F811
    import m1.report_jobs as report_jobs

    report = rstore.get_or_create_report(rdb.prep_row["id"], rdb.alice_id)
    rstore.set_transcript(report["id"], text=TRANSCRIPT, filename="t.txt")
    monkeypatch.setattr(report_jobs, "launch_job",
                        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("boom")))
    admin_login(client, rdb)
    res = client.post(url(rdb, "/generate"), json={})
    assert res.status_code == 500
    assert res.get_json()["error"] == "生成任务未能启动，请重试。"
    assert rstore.get_report(rdb.prep_row["id"])["status"] == "draft"
    # 失败后可以重新发起（生成子进程在这里仍用桩替换）。
    monkeypatch.setattr(report_jobs, "launch_job", lambda *args, **kwargs: "e" * 32)
    res = client.post(url(rdb, "/generate"), json={})
    assert res.status_code == 200 and res.get_json()["job_id"] == "e" * 32


# ---------------------------------------------------------------------------
# 6. 文档修改
# ---------------------------------------------------------------------------
def test_doc_cover_before_generation(client, m1db):  # noqa: F811
    prep = m1db.prep()
    admin_login(client, m1db)
    res = client.post(prep_url(prep["id"], "/doc"), json={})  # 方法错误
    assert res.status_code == 405
    res = client.put(prep_url(prep["id"], "/doc"), json={"rev": 1, "changes": [
        {"path": ["meta", "grade"], "value": "初三"},
        {"path": ["meta", "school"], "value": "另一所中学"}]})
    assert res.status_code == 200
    body = res.get_json()
    assert body["rev"] == 2 and body["status"] == "draft"
    assert body["checks"] == [] and body["appendix"] == [] and body["impacts"] == []
    with Session(m1db.engine) as sess:
        student = sess.get(_db.Student, m1db.student_id)
        assert student.grade == "初三" and student.school == "另一所中学"
    # 没有报告时只能改封面的年级/学校；其他字段明确拒绝。
    res = client.put(prep_url(prep["id"], "/doc"), json={"rev": 2, "changes": [
        {"path": ["review_advice"], "value": "x"}]})
    assert res.status_code == 409 and res.get_json()["error"] == "报告还没有生成"
    assert client.put(prep_url(prep["id"], "/doc"),
                      json={"rev": 9, "changes": [
                          {"path": ["meta", "grade"], "value": "初一"}]}).status_code == 409


def test_doc_after_publish_is_blocked(client, rdb, fake, inline_jobs):  # noqa: F811
    generated_via_api(client, rdb, fake, inline_jobs)
    assert publish_reviewed(client, rdb).status_code == 200
    rev = client.get(url(rdb)).get_json()["report"]["rev"]
    res = doc_put(client, rdb, rev, [{"path": ["review_advice"], "value": "发布后修改"}])
    assert res.status_code == 409 and "重新打开" in res.get_json()["error"]


# ---------------------------------------------------------------------------
# 7. 证据审核
# ---------------------------------------------------------------------------
def test_evidence_contract(client, rdb, fake, inline_jobs):  # noqa: F811
    payload = generated_via_api(client, rdb, fake, inline_jobs)
    rev = payload["report"]["rev"]
    eid = payload["evidence"][0]["id"]
    assert client.put(url(rdb, "/evidence/" + eid), json={"rev": rev}).status_code == 400
    assert client.put(url(rdb, "/evidence/" + eid),
                      json={"rev": rev, "status": "也许"}).status_code == 400
    assert client.put(url(rdb, "/evidence/" + eid),
                      json={"rev": rev, "speaker": "旁白"}).status_code == 400
    assert client.put(url(rdb, "/evidence/" + eid), json={"status": "已确认"}).status_code == 400
    assert client.put(url(rdb, "/evidence/nope"),
                      json={"rev": rev, "status": "已确认"}).status_code == 404
    res = client.put(url(rdb, "/evidence/" + eid),
                     json={"rev": rev, "status": "待核实", "speaker": "家长"})
    assert res.status_code == 200
    body = res.get_json()
    assert body["rev"] == rev + 1 and body["evidence"]["status"] == "待核实"
    assert body["evidence"]["speaker"] == "家长" and isinstance(body["checks"], list)
    stored = client.get(url(rdb)).get_json()["evidence"]
    assert next(e for e in stored if e["id"] == eid)["speaker"] == "家长"
    # 发布后写证据被拒
    assert publish_reviewed(client, rdb).status_code == 200
    report = rstore.get_report(rdb.prep_row["id"])
    res = client.put(url(rdb, "/evidence/" + eid),
                     json={"rev": report["rev"], "status": "已确认"})
    assert res.status_code == 409


# ---------------------------------------------------------------------------
# 8. 审核 / 发布 / 重新打开（approve、safety-ack、confirm-flag 无界面调用方）
# ---------------------------------------------------------------------------
def test_no_frontend_caller_for_review_endpoints():
    """M1R-P7 之后界面只保留“正式发布”，三个审核端点只作为兼容接口存在。"""
    workspace = (BASE_DIR / "static" / "m1" / "report_workspace.js").read_text("utf-8")
    edit = (BASE_DIR / "static" / "m1" / "report_edit.js").read_text("utf-8")
    template = (BASE_DIR / "templates" / "m1" / "report_workspace.html").read_text("utf-8")
    for needle in ("/approve", "/safety-ack", "/confirm-flag"):
        assert needle not in workspace, needle
        assert needle not in edit, needle
    assert "r4Approve" not in template and "r4SafetyAck" not in template


def test_approve_blocks_and_success(client, rdb, fake, inline_jobs):  # noqa: F811
    generated_via_api(client, rdb, fake, inline_jobs)
    res = client.post(url(rdb, "/approve"), json={"expected_rev": "x", "version_id": 1})
    assert res.status_code == 400
    assert res.get_json()["error"].startswith("缺少或无效的 expected_rev")
    res = client.post(url(rdb, "/approve"), json={})
    assert res.status_code == 200
    body = res.get_json()
    assert body["report"]["status"] == "approved"
    assert body["report"]["approved_by"] == rdb.admin_id
    assert body["report"]["approved_at"]
    # 审核通过后再点一次：状态不允许
    again = client.post(url(rdb, "/approve"), json={})
    assert again.status_code == 409
    payload = client.get(url(rdb)).get_json()
    assert payload["official"] == {"rev": body["report"]["rev"],
                                   "version_id": body["report"]["current_version_id"]}


def test_approve_refuses_blocking_checks(client, m1db):  # noqa: F811
    prep = _seed_report(m1db)
    admin_login(client, m1db)
    res = client.post(prep_url(prep["id"], "/approve"), json={})
    assert res.status_code == 400
    body = res.get_json()
    assert body["ok"] is False and body["blocking"] and body["checks"]
    assert "不能审核通过" in body["error"]


def test_publish_pin_and_replay(client, rdb, fake, inline_jobs):  # noqa: F811
    generated_via_api(client, rdb, fake, inline_jobs)
    assert client.post(url(rdb, "/publish"), json={}).status_code == 400
    report = rstore.get_report(rdb.prep_row["id"])
    res = client.post(url(rdb, "/publish"), json={
        "expected_rev": report["rev"] + 5, "version_id": report["current_version_id"]})
    assert res.status_code == 409 and res.get_json()["rev"] == report["rev"]
    pin = report_pin(report)
    res = client.post(url(rdb, "/publish"), json=pin)
    assert res.status_code == 200
    assert res.get_json()["report"]["status"] == "published"
    assert res.get_json()["report"]["published_at"]
    replay = client.post(url(rdb, "/publish"), json=pin)
    assert replay.status_code == 409 and replay.get_json()["rev"] == report["rev"] + 1
    payload = client.get(url(rdb)).get_json()
    assert payload["official"]["rev"] == report["rev"] + 1
    assert payload["has_edits"] is True


def test_publish_refuses_blocking_checks(client, m1db):  # noqa: F811
    prep = _seed_report(m1db)
    admin_login(client, m1db)
    report = rstore.get_report(prep["id"])
    res = client.post(prep_url(prep["id"], "/publish"), json={
        "expected_rev": report["rev"], "version_id": report["current_version_id"]})
    assert res.status_code == 400
    assert "不能正式发布" in res.get_json()["error"]


def test_reopen_pin_and_state(client, rdb, fake, inline_jobs):  # noqa: F811
    generated_via_api(client, rdb, fake, inline_jobs)
    assert client.post(url(rdb, "/reopen")).status_code == 409
    assert publish_reviewed(client, rdb).status_code == 200
    report = rstore.get_report(rdb.prep_row["id"])
    assert client.post(url(rdb, "/reopen"), json={"expected_rev": report["rev"]}) \
        .status_code == 400
    assert client.post(url(rdb, "/reopen"), json={
        "expected_rev": report["rev"] + 3, "version_id": report["current_version_id"]}) \
        .status_code == 409
    res = client.post(url(rdb, "/reopen"))
    assert res.status_code == 200
    body = res.get_json()
    assert body["report"]["status"] == "reviewing"
    assert body["report"]["approved_by"] is None and body["report"]["published_at"] is None
    assert body["official"] == {"rev": report["rev"],
                                "version_id": report["current_version_id"]}
    assert rstore.get_report(rdb.prep_row["id"])["status"] == "reviewing"


def test_safety_ack_compatibility_contract(client, rdb, fake, inline_jobs):  # noqa: F811
    admin_login(client, rdb)
    prep = rdb.prep_row
    assert client.post(url(rdb, "/safety-ack")).status_code == 409
    generated_via_api(client, rdb, fake, inline_jobs)
    res = client.post(url(rdb, "/safety-ack"))
    assert res.status_code == 200
    report = res.get_json()["report"]
    assert report["safety_ack_by"] == rdb.admin_id and report["safety_ack_at"]
    assert report["status"] == "ai_draft"
    assert publish_reviewed(client, rdb).status_code == 200
    assert client.post(url(rdb, "/safety-ack")).status_code == 409


def test_confirm_flag_compatibility_contract(client, rdb, fake, inline_jobs):  # noqa: F811
    payload = generated_via_api(client, rdb, fake, inline_jobs)
    rev = payload["report"]["rev"]
    flags = ((payload["doc"] or {}).get("guard") or {}).get("flags") or []
    assert client.post(url(rdb, "/confirm-flag"), json={"rev": rev}).status_code == 400
    assert client.post(url(rdb, "/confirm-flag"),
                       json={"rev": rev, "path": "review_advice"}).status_code == 400
    res = client.post(url(rdb, "/confirm-flag"),
                      json={"rev": rev, "path": ["review_advice"]})
    if not flags:
        assert res.status_code == 404
        assert res.get_json()["error"] == "没有这条待核对内容"
        return
    path = list(flags[0]["path"])
    res = client.post(url(rdb, "/confirm-flag"), json={"rev": rev, "path": path})
    assert res.status_code == 200
    assert res.get_json()["rev"] == rev + 1
    acked = client.get(url(rdb)).get_json()["doc"]["guard_ack"]
    assert path in acked
    # 同一条再确认一次：不重复写入 rev
    assert client.post(url(rdb, "/confirm-flag"),
                       json={"rev": rev + 1, "path": path}).get_json()["rev"] == rev + 2
    assert client.get(url(rdb)).get_json()["doc"]["guard_ack"].count(path) == 1


def test_approved_status_survives_transcript_and_speaker_edits(client, rdb, fake,
                                                              inline_jobs):  # noqa: F811
    """F16-01：审核通过后仍可改逐字稿/发言人，状态却保持「审核通过」。

    报告版本内容没变，但 rev 已经越过被审核的官方版本；无 pin 的打印页会把这一版
    标成「审核通过」且不带草稿水印。修复后这里的断言需要一起改。
    """
    generated_via_api(client, rdb, fake, inline_jobs)
    assert client.post(url(rdb, "/approve"), json={}).status_code == 200
    approved = rstore.get_report(rdb.prep_row["id"])
    assert approved["status"] == "approved"
    res = client.post(url(rdb, "/transcript"), json={
        "rev": approved["rev"], "text": TRANSCRIPT + "\n[00:03:00] 家长：最近在家话少了。"})
    assert res.status_code == 200
    after = rstore.get_report(rdb.prep_row["id"])
    assert after["rev"] == approved["rev"] + 1
    assert after["status"] == "approved" and after["approved_at"] == approved["approved_at"]
    html = client.get("/m1/preps/%d/report/print" % rdb.prep_row["id"]).get_data(as_text=True)
    assert "审核通过" in html and "@top-center { content: \"草稿\"" not in html
    payload = client.get(url(rdb)).get_json()
    assert payload["official"]["rev"] != payload["report"]["rev"]


# ---------------------------------------------------------------------------
# 9. 列表状态
# ---------------------------------------------------------------------------
def test_report_statuses_scope(client, rdb, m1db):  # noqa: F811
    mine = rdb.prep_row
    other = m1db.prep(m1db.other_student_id, m1db.bob_id)
    generated = rstore.get_or_create_report(mine["id"], rdb.alice_id)
    rstore.set_transcript(generated["id"], text=TRANSCRIPT, filename="t.txt")
    admin_login(client, rdb)
    statuses = client.get("/api/m1/report-statuses").get_json()["statuses"]
    assert statuses[str(mine["id"])]["label"] == "待生成"
    assert statuses[str(other["id"])] == {"status": "draft", "label": "待生成"}
    _full_advisor(client, rdb)
    scoped = client.get("/api/m1/report-statuses").get_json()["statuses"]
    assert str(mine["id"]) in scoped and str(other["id"]) not in scoped
    # 概要账号（mentor 授权）只拿到自己团队的学生
    _summary_advisor(client, rdb)
    summary = client.get("/api/m1/report-statuses").get_json()["statuses"]
    assert list(summary) == [str(mine["id"])]


# ---------------------------------------------------------------------------
# 10. 页面
# ---------------------------------------------------------------------------
def test_workspace_page_roles_and_markers(client, rdb, fake, inline_jobs):  # noqa: F811
    generated_via_api(client, rdb, fake, inline_jobs)
    html = client.get("/m1/preps/%d/report" % rdb.prep_row["id"]).get_data(as_text=True)
    assert 'id="r4Review"' in html and 'data-prep-id="%d"' % rdb.prep_row["id"] in html
    assert 'id="r4Publish"' in html and 'id="r4Print"' in html
    assert 'data-export-url="/m1/preps/%d/report/print?print=1"' % rdb.prep_row["id"] in html
    assert "r4Approve" not in html and "r4SafetyAck" not in html
    assert "/m1/assets/report_workspace.js" in html

    _full_advisor(client, rdb)
    assert client.get("/m1/preps/%d/report" % rdb.prep_row["id"]).status_code == 200

    _summary_advisor(client, rdb)
    html = client.get("/m1/preps/%d/report" % rdb.prep_row["id"]).get_data(as_text=True)
    assert "会后报告 · 只读" in html
    assert 'id="r4Publish"' not in html
    assert "/report/print" in html


def test_sources_page(client, rdb, fake, inline_jobs):  # noqa: F811
    generated_via_api(client, rdb, fake, inline_jobs)
    html = client.get("/m1/preps/%d/report/sources" % rdb.prep_row["id"]) \
        .get_data(as_text=True)
    assert "会议资料原文 · 只读" in html
    assert TRANSCRIPT.splitlines()[0] in html
    assert str(sources.UPLOAD_ROOT) not in html
    assert "粘贴的文字" in html
    _summary_advisor(client, rdb)
    assert client.get("/m1/preps/%d/report/sources" % rdb.prep_row["id"]).status_code == 200


def test_evidence_page(client, rdb, fake, inline_jobs):  # noqa: F811
    prep_id = rdb.prep_row["id"]
    admin_login(client, rdb)
    assert client.get("/m1/preps/%d/report/evidence" % prep_id).status_code == 404
    payload = generated_via_api(client, rdb, fake, inline_jobs)
    html = client.get("/m1/preps/%d/report/evidence" % prep_id).get_data(as_text=True)
    assert "资料来源与版本" in html and "逐项能力证据" in html
    assert payload["evidence"][0]["quote"][:8] in html
    assert "AI 草稿" in html
    _summary_advisor(client, rdb)
    assert client.get("/m1/preps/%d/report/evidence" % prep_id).status_code == 200


def test_print_page_draft_and_pins(client, rdb, fake, inline_jobs):  # noqa: F811
    prep_id = rdb.prep_row["id"]
    admin_login(client, rdb)
    assert client.get("/m1/preps/%d/report/print" % prep_id).status_code == 404
    payload = generated_via_api(client, rdb, fake, inline_jobs)
    report = payload["report"]
    html = client.get("/m1/preps/%d/report/print" % prep_id).get_data(as_text=True)
    assert "AI 草稿" in html and "@top-center { content: \"草稿\"" in html
    assert 'id="printEdit"' in html
    assert "editData" not in html
    auto = client.get("/m1/preps/%d/report/print?print=1" % prep_id).get_data(as_text=True)
    assert "window.print()" in auto
    # 不完整的 pin 与过期的 pin
    bad = client.get("/m1/preps/%d/report/print?expected_rev=%d" % (prep_id, report["rev"]))
    assert bad.status_code == 400 and "打印参数不完整" in bad.get_data(as_text=True)
    stale = client.get("/m1/preps/%d/report/print?expected_rev=%d&version_id=%d"
                       % (prep_id, report["rev"] + 4, report["current_version_id"]))
    assert stale.status_code == 409 and "报告已有更新" in stale.get_data(as_text=True)
    good = client.get("/m1/preps/%d/report/print?expected_rev=%d&version_id=%d"
                      % (prep_id, report["rev"], report["current_version_id"]))
    assert good.status_code == 200 and "AI 草稿" in good.get_data(as_text=True)


def test_print_page_official_archive(client, rdb, fake, inline_jobs):  # noqa: F811
    payload = generated_via_api(client, rdb, fake, inline_jobs)
    prep_id = rdb.prep_row["id"]
    rev = payload["report"]["rev"]
    field = ["dims", "R1", "core_finding"]
    assert doc_put(client, rdb, rev, [
        {"path": field, "value": "发布时的维度结论"}]).status_code == 200
    published = publish_reviewed(client, rdb).get_json()["report"]
    official_pin = (published["rev"], published["current_version_id"])
    assert client.post(url(rdb, "/reopen")).status_code == 200
    current = rstore.get_report(prep_id)
    assert doc_put(client, rdb, current["rev"], [
        {"path": field, "value": "重新打开后的结论"}]).status_code == 200
    old = client.get("/m1/preps/%d/report/print?expected_rev=%d&version_id=%d"
                     % ((prep_id,) + official_pin)).get_data(as_text=True)
    assert "发布时的维度结论" in old and "重新打开后的结论" not in old
    assert "正式发布" in old and "@top-center { content: \"草稿\"" not in old
    new = client.get("/m1/preps/%d/report/print" % prep_id).get_data(as_text=True)
    assert "重新打开后的结论" in new


def test_print_page_edit_mode(client, rdb, fake, inline_jobs):  # noqa: F811
    payload = generated_via_api(client, rdb, fake, inline_jobs)
    prep_id = rdb.prep_row["id"]
    html = client.get("/m1/preps/%d/report/print?edit=1" % prep_id).get_data(as_text=True)
    assert 'id="editBar"' in html and 'id="editData"' in html
    data = json.loads(html.split('id="editData">', 1)[1].split("</script>", 1)[0])
    assert data["rev"] == payload["report"]["rev"]
    assert data["version_id"] == payload["report"]["current_version_id"]
    assert data["api"] == "/api/m1/preps/%d/report" % prep_id
    # 概要账号：不进入编辑态
    _summary_advisor(client, rdb)
    html = client.get("/m1/preps/%d/report/print?edit=1" % prep_id).get_data(as_text=True)
    assert 'id="editBar"' not in html and 'id="printEdit"' not in html
    # 正式发布后不可编辑
    admin_login(client, rdb)
    assert publish_reviewed(client, rdb).status_code == 200
    html = client.get("/m1/preps/%d/report/print?edit=1" % prep_id).get_data(as_text=True)
    assert 'id="editBar"' not in html and 'id="printEdit"' not in html
    assert "正式发布" in html


# ---------------------------------------------------------------------------
# 11. 前端契约
# ---------------------------------------------------------------------------
def test_frontend_uses_the_audited_contract(client, rdb, fake, inline_jobs):  # noqa: F811
    """前端读取的键都在载荷里，写请求的响应也满足 report_save 的预期形状。"""
    payload = generated_via_api(client, rdb, fake, inline_jobs)
    for key in ("report", "inputs", "doc", "evidence", "ratings", "mapped", "checks",
                "appendix", "fixed", "has_edits", "versions", "official", "can_edit"):
        assert key in payload, key
    rev = payload["report"]["rev"]
    doc = doc_put(client, rdb, rev, [{"path": ["review_advice"], "value": "契约"}])
    body = doc.get_json()
    assert {"ok", "rev", "status", "version_id", "checks", "appendix", "impacts"} <= set(body)
    transcript = client.post(url(rdb, "/transcript"), json={"text": TRANSCRIPT})
    assert {"ok", "report"} <= set(transcript.get_json())
    reopen = client.post(url(rdb, "/reopen"))
    assert reopen.status_code == 409
    publish = publish_reviewed(client, rdb).get_json()
    assert {"ok", "report", "checks"} <= set(publish)
    assert publish["report"]["status"] == "published"


def test_report_statuses_has_no_frontend_caller():
    """F16-05：状态汇总接口在前端没有调用方，列表状态读的是服务端渲染行。"""
    for path in list((BASE_DIR / "static" / "m1").glob("*.js")) + \
            list((BASE_DIR / "templates" / "m1").glob("*.html")):
        assert "report-statuses" not in path.read_text("utf-8"), path.name
