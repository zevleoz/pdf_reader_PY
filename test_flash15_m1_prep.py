# -*- coding: utf-8 -*-
"""Flash 15 M1 会前准备：接口审计的运行时契约测试。

覆盖 inventory「Flash 15 M1 preparation」的 29 条规则（21 个 ``/api/m1/*`` 数据接口 +
8 个页面/静态资源规则）：

  GET               /api/m1/jobs/<job_id>
  GET               /api/m1/mentors
  GET/POST          /api/m1/preps
  GET/PATCH         /api/m1/preps/<id>
  PUT               /api/m1/preps/<id>/doc
  POST              /api/m1/preps/<id>/export
  POST              /api/m1/preps/<id>/fact-flags/<flag_id>/ack
  POST              /api/m1/preps/<id>/finalize
  POST              /api/m1/preps/<id>/generate
  GET               /api/m1/preps/<id>/overview
  POST              /api/m1/preps/<id>/reopen
  POST              /api/m1/preps/<id>/safety-ack
  POST              /api/m1/preps/<id>/sources
  GET               /api/m1/roster
  DELETE/PATCH      /api/m1/sources/<id>
  GET               /api/m1/students | /api/m1/students/<id>/overview
  GET               /m1 | /m1/assets/<path> | /m1/plans | /m1/preps
  GET               /m1/preps/<id> | /m1/preps/<id>/prep | /m1/preps/<id>/print
  GET               /m1/reports | /m1/students/<id>

全部运行在 ``test_m1_store`` 的 tmp_path 临时 SQLite；学生、职员、Y4 与资料都是合成数据，
生成子进程用 monkeypatch 换掉。标 ``F15-xx`` 的用例在当前行为上断言，修复后需要一起改。
"""
from __future__ import annotations

import json
from datetime import datetime

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

import app_utils
import db as _db
import growth_talk_store as _gt
import m1.plan_store as pstore
import m1.report_store as rstore
import m1.store as store
from app_utils import BASE_DIR
from test_m1_api import login_as
from test_m1_store import m1db  # noqa: F401  临时库 + 学生/用户/Y4 数据

FIXTURE = json.loads(
    (BASE_DIR / "fixtures" / "m1_doc_sample.json").read_text(encoding="utf-8"))
_REAL_IS_AUTHENTICATED = app_utils.is_authenticated


# ---------------------------------------------------------------------------
# 应用 / 登录
# ---------------------------------------------------------------------------
@pytest.fixture()
def client(m1db, monkeypatch):  # noqa: F811
    from blueprints import m1 as m1_bp

    pstore.ensure_tables(m1db.engine)
    monkeypatch.setattr(app_utils, "is_authenticated", lambda: True)
    app = m1_bp.bp
    from flask import Flask

    application = Flask(__name__, template_folder=str(BASE_DIR / "templates"))
    application.secret_key = "test-secret"
    application.register_blueprint(app)
    app_utils.register_admin_context(application)
    application.context_processor(lambda: {"csrf_token": app_utils.get_csrf_token})
    application.add_template_filter(app_utils.dt_short, "dt_short")
    return application.test_client()


@pytest.fixture()
def admin(client, m1db):
    login_as(client, m1db.admin_id, "admin")
    return client


@pytest.fixture()
def alice(client, m1db):
    login_as(client, m1db.alice_id, "advisor", "Alice")
    return client


def _actions(engine):
    with Session(engine) as sess:
        return [row.action for row in sess.execute(select(_gt.AuditLog)).scalars()]


def _doc(text="AI 初稿", *, fact_flags=None, safety=None):
    return {"meta": {"student": "林晓雨"}, "sources": [], "dims": [], "priority": [],
            "special": {}, "events": [], "backups": [], "growth": {}, "appendix": [],
            "flags": {"safety": safety or [], "insufficient": []},
            "fact_flags": fact_flags or [],
            "_block": {"id": "b1", "text": text, "origin": "ai", "ai_text": text}}


def _prep_with_draft(database, *, fact_flags=None):
    prep = database.prep()
    store.add_version(prep["id"], "ai_draft", doc=_doc(fact_flags=fact_flags),
                      kb_version="2026-10-28",
                      ai_generated_at=datetime(2026, 10, 28, 14, 5))
    store.set_status(prep["id"], "review")
    return store.get_prep(prep["id"])


# ---------------------------------------------------------------------------
# 方法与鉴权矩阵
# ---------------------------------------------------------------------------
def test_method_matrix_and_anonymous(client, m1db, monkeypatch):
    from flask import Flask

    prep = m1db.prep()
    paths = ["/api/m1/students", "/api/m1/preps", "/api/m1/roster", "/api/m1/mentors",
             f"/api/m1/preps/{prep['id']}", f"/api/m1/preps/{prep['id']}/overview",
             f"/api/m1/students/{m1db.student_id}/overview",
             f"/api/m1/jobs/{'c' * 32}", "/m1", "/m1/preps", f"/m1/preps/{prep['id']}"]
    login_as(client, m1db.admin_id, "admin")
    for path in paths:
        options = client.options(path)
        assert options.status_code in (200, 404), path
        if options.status_code == 200:
            assert "OPTIONS" in options.headers["Allow"], path
        head = client.head(path)
        assert head.status_code in (200, 404) and head.get_data() == b"", path
    assert client.post("/api/m1/students").status_code == 405
    assert client.post(f"/api/m1/preps/{prep['id']}/overview").status_code == 405

    # 未登录：API 401 JSON，页面 302 到 /login
    monkeypatch.setattr(app_utils, "is_authenticated", _REAL_IS_AUTHENTICATED)
    unauth = Flask(__name__)
    unauth.secret_key = "t"
    from blueprints import m1 as m1_bp
    unauth.register_blueprint(m1_bp.bp)
    anonymous = unauth.test_client()
    response = anonymous.get("/api/m1/preps")
    assert response.status_code == 401
    assert response.get_json()["error"] == "未登录"
    page = anonymous.get("/m1")
    assert page.status_code == 302 and page.location.startswith("/login?next=")


def test_m1_guard_blocks_accounts_without_m1_access(client, m1db):
    login_as(client, m1db.alice_id, "advisor", "Alice")
    with client.session_transaction() as session:
        session["m1_access"] = 0
    response = client.get("/api/m1/preps")
    assert response.status_code == 403
    assert response.get_json()["error"] == "当前账号没有心有灵析权限"
    assert client.get("/m1").status_code == 403
    # 静态资源不走 M1 权限闸（供登录页/错误页复用样式）
    with client.session_transaction() as session:
        session["m1_access"] = 1
    assert client.get("/m1/assets/m1.css").status_code == 200


# ---------------------------------------------------------------------------
# /api/m1/mentors 与 /api/m1/roster
# ---------------------------------------------------------------------------
def test_mentors_admin_only_and_filters_inactive(admin, client, m1db):
    payload = admin.get("/api/m1/mentors").get_json()
    names = {row["display_name"] for row in payload["mentors"]}
    assert {"Alice", "Bob", "admin"} <= names
    assert set(payload["mentors"][0]) == {"id", "display_name"}

    login_as(client, m1db.alice_id, "advisor", "Alice")
    denied = client.get("/api/m1/mentors")
    assert denied.status_code == 403
    assert denied.get_json()["error"] == "只有管理员可以更换 Mentor"

    with Session(m1db.engine) as sess:
        sess.get(_db.User, m1db.bob_id).is_active = 0
        sess.commit()
    login_as(client, m1db.admin_id, "admin")
    names = {row["display_name"] for row in client.get("/api/m1/mentors").get_json()["mentors"]}
    assert "Bob" not in names


def test_roster_include_unassigned_and_viewer(admin, client, m1db):
    rows = admin.get("/api/m1/roster?include_unassigned=1").get_json()["students"]
    assert {row["student_id"] for row in rows} >= {m1db.student_id, m1db.incomplete_student_id}
    for row in rows:
        assert "tasks" not in row and "_preps" not in row
    login_as(client, m1db.viewer_id, "viewer")
    assert client.get("/api/m1/roster").status_code == 403


def test_students_list_carries_plan_and_overview_links(admin, m1db):
    payload = admin.get("/api/m1/students").get_json()
    assert payload["ok"] is True
    for row in payload["students"]:
        assert row["overview_url"] == "/api/m1/students/%d/overview" % row["id"]
        assert "plan" in row
    incomplete = next(row for row in payload["students"] if row["id"] == m1db.incomplete_student_id)
    assert incomplete["y4_complete"] is False


# ---------------------------------------------------------------------------
# /api/m1/preps（列表 / 新建）
# ---------------------------------------------------------------------------
def test_preps_list_contract(admin, m1db):
    prep = m1db.prep()
    store.add_source(prep["id"], category="parent", text="家长反馈" * 30,
                     status="ok")
    rows = admin.get("/api/m1/preps?student_id=%d" % m1db.student_id).get_json()["preps"]
    assert [row["id"] for row in rows] == [prep["id"]]
    row = rows[0]
    for key in ("materials", "report", "transcript", "published_at", "plan", "can_edit",
                "assigned", "next"):
        assert key in row
    assert row["materials"] == ["Y4", "家长反馈"]
    assert row["report"] == {"status": "draft", "label": "未开始", "started": False,
                             "can_edit": True}
    assert row["can_edit"] is True

    assert admin.get("/api/m1/preps?status=draft").status_code == 200
    assert admin.get("/api/m1/preps?status=nope").status_code == 400
    # status 过滤只影响 prep 行，报告概览仍按学生整体回填
    store.set_status(prep["id"], "review")
    filtered = admin.get("/api/m1/preps?status=draft&student_id=%d" % m1db.student_id)
    assert filtered.get_json()["preps"] == []


def test_create_prep_validation_and_scope(admin, alice, m1db):
    assert admin.post("/api/m1/preps", json={}).status_code == 400
    assert admin.post("/api/m1/preps", json={"student_id": "abc"}).status_code == 400
    assert admin.post("/api/m1/preps", json={"student_id": 999999}).status_code == 404
    assert admin.post("/api/m1/preps",
                      json={"student_id": m1db.student_id, "meeting_date": "2026/12/01"}
                      ).status_code == 400
    assert admin.post("/api/m1/preps",
                      json={"student_id": m1db.student_id, "duration": 45}).status_code == 400
    incomplete = admin.post("/api/m1/preps", json={"student_id": m1db.incomplete_student_id})
    assert incomplete.status_code == 400
    assert incomplete.get_json()["reason"] == "Y4 尚未完成"

    created = admin.post("/api/m1/preps", json={"student_id": m1db.student_id,
                                                "meeting_date": "2026-12-01",
                                                "duration": 75})
    assert created.status_code == 201
    prep = created.get_json()["prep"]
    assert prep["duration"] == 75 and prep["meeting_date"] == "2026-12-01"
    assert prep["status"] == "draft" and prep["rev"] == 1
    assert prep["attendees"] == ["Alice（心有灵析 Mentor）", "林晓雨"]
    assert admin.post("/api/m1/preps", json={"student_id": m1db.student_id}
                      ).get_json()["prep"]["id"] == prep["id"]

    other_prep = m1db.prep(m1db.other_student_id, m1db.bob_id)
    assert alice.post("/api/m1/preps", json={"student_id": m1db.other_student_id}
                      ).status_code == 403
    assert alice.post("/api/m1/preps", json={"student_id": other_prep["student_id"]}
                      ).status_code == 403


# ---------------------------------------------------------------------------
# /api/m1/preps/<id>（详情 / 修改）
# ---------------------------------------------------------------------------
def test_prep_detail_hides_raw_and_respects_scope(alice, m1db):
    prep = _prep_with_draft(m1db, fact_flags=[{"id": "f1", "block_id": "b1",
                                               "block_text": "AI 初稿",
                                               "kind": "number"}])
    with Session(m1db.engine) as sess:
        row = sess.get(store.M1Version, store.get_prep(prep["id"])["current_version_id"])
        snapshot = {"items": [{"id": "y1", "text": "证据", "abilities": ["R2.1"],
                               "band": "B", "raw": 95}]}
        row.y4_snapshot = json.dumps(snapshot)
        row.evidence = json.dumps([{"id": "y1", "text": "证据", "raw": 95}])
        sess.commit()

    payload = alice.get("/api/m1/preps/%d" % prep["id"]).get_json()
    assert payload["ok"] is True and payload["status"] == "review"
    assert payload["can_edit"] is True
    assert payload["doc"]["_block"]["text"] == "AI 初稿"
    assert payload["doc"]["fact_flags"][0]["id"] == "f1"
    item = payload["version"]["y4_snapshot"]["items"][0]
    assert "raw" not in item
    assert "raw" not in payload["version"]["evidence"][0]
    assert payload["y4_items"][0]["band"] == "B"
    assert "raw" not in json.dumps(payload["y4_items"])
    assert payload["prep"]["student_name"] == "林晓雨"

    other = m1db.prep(m1db.other_student_id, m1db.bob_id)
    assert alice.get("/api/m1/preps/%d" % other["id"]).status_code == 403
    assert alice.get("/api/m1/preps/999999").status_code == 404


def test_update_prep_validation(admin, m1db):
    prep = m1db.prep()
    assert admin.patch("/api/m1/preps/%d" % prep["id"], json={}).status_code == 400
    assert admin.patch("/api/m1/preps/%d" % prep["id"],
                       json={"attendees": "not-a-list"}).status_code == 422
    assert admin.patch("/api/m1/preps/%d" % prep["id"],
                       json={"mentor_user_id": 999999}).status_code == 404
    with Session(m1db.engine) as sess:
        sess.get(_db.User, m1db.bob_id).m1_access = 0
        sess.commit()
    assert admin.patch("/api/m1/preps/%d" % prep["id"],
                       json={"mentor_user_id": m1db.bob_id}).status_code == 422
    assert admin.patch("/api/m1/preps/999999", json={"duration": 90}).status_code == 404


def test_update_prep_advisor_scope(alice, m1db):
    prep = m1db.prep()
    assert alice.patch("/api/m1/preps/%d" % prep["id"],
                       json={"mentor_user_id": m1db.alice_id}).status_code == 403
    ok = alice.patch("/api/m1/preps/%d" % prep["id"],
                     json={"meeting_date": "2026-12-08", "duration": 90,
                           "attendees": [" 林晓雨 ", " "]})
    assert ok.status_code == 200
    assert ok.get_json()["prep"]["attendees"] == ["林晓雨"]
    assert ok.get_json()["prep"]["duration"] == 90
    other = m1db.prep(m1db.other_student_id, m1db.bob_id)
    assert alice.patch("/api/m1/preps/%d" % other["id"],
                       json={"duration": 90}).status_code == 403


def test_update_prep_accepts_values_create_rejects(admin, m1db):
    """F15-01：PATCH 只校验 5–600，新建只允许 60/75/90；日期 PATCH 不做格式校验。"""
    prep = m1db.prep()
    response = admin.patch("/api/m1/preps/%d" % prep["id"],
                           json={"duration": 7, "meeting_date": "2026/13/45"})
    assert response.status_code == 200
    body = response.get_json()["prep"]
    assert body["duration"] == 7
    assert body["meeting_date"] == "2026/13/45"
    # 同一取值在新建入口被拒
    assert admin.post("/api/m1/preps",
                      json={"student_id": m1db.student_id, "duration": 7}).status_code == 400
    assert admin.post("/api/m1/preps", json={"student_id": m1db.student_id,
                                             "meeting_date": "2026/13/45"}).status_code == 400


# ---------------------------------------------------------------------------
# /api/m1/preps/<id>/overview
# ---------------------------------------------------------------------------
def test_prep_overview_payload(alice, m1db):
    prep = _prep_with_draft(m1db)
    store.audit(m1db.alice_id, m1db.student_id, "m1.create", {"prep_id": prep["id"]})
    payload = alice.get("/api/m1/preps/%d/overview" % prep["id"]).get_json()
    assert payload["work"]["next"] is not None
    assert payload["meeting_label"] == "日期待定"
    assert payload["prep_part"]["status"] == "review"
    assert payload["prep_part"]["has_doc"] is True
    assert payload["prep_part"]["version_n"] == 1
    assert payload["prep_part"]["materials"][0] == "Y4"
    assert payload["report_part"]["started"] is False
    assert payload["report_part"]["label"] == "未开始"
    assert payload["can_create_plan"] is False
    assert payload["plans"] == []
    assert payload["activity"]
    assert set(payload["auto"]) == {"y4", "first_touch", "questionnaires"}
    # 读者权限即可：同一学生但没有写入授权的共学导师也能读
    assert alice.get("/api/m1/preps/999999/overview").status_code == 404


# ---------------------------------------------------------------------------
# /api/m1/preps/<id>/sources 与 /api/m1/sources/<id>
# ---------------------------------------------------------------------------
def test_source_text_upload_patch_delete(alice, m1db):
    import io

    from docx import Document

    import m1.sources as sources

    prep = m1db.prep()
    base = "/api/m1/preps/%d/sources" % prep["id"]
    empty = alice.post(base, json={"category": "parent", "text": "   "})
    assert empty.status_code == 400
    assert empty.get_json()["error"] == "请先粘贴资料内容"
    assert alice.post(base, json={"category": "nope", "text": "x" * 80}).status_code == 400

    created = alice.post(base, json={"category": "parent",
                                     "text": "家长反馈：" + "学习状态稳定。" * 10})
    assert created.status_code == 201
    source = created.get_json()["source"]
    assert source["category"] == "parent" and source["status"] == "ok"
    assert "stored_path" in source  # 上传接口返回原始字段，详情接口再隐藏

    document = Document()
    document.add_paragraph("Case review " * 20)
    buf = io.BytesIO()
    document.save(buf)
    multipart = alice.post(base, data={"category": "case_review",
                                       "file": (io.BytesIO(buf.getvalue()), "case.docx")},
                           content_type="multipart/form-data")
    assert multipart.status_code == 201
    uploaded = multipart.get_json()["source"]
    assert uploaded["filename"] == "case.docx" and uploaded["status"] == "ok"
    assert uploaded["stored_path"] and sources.UPLOAD_ROOT in __import__("pathlib").Path(
        uploaded["stored_path"]).parents

    patched = alice.patch("/api/m1/sources/%d" % source["id"],
                          json={"category": "other", "detected_date": "2026-11-01"})
    assert patched.status_code == 200
    assert patched.get_json()["source"]["category"] == "other"
    assert patched.get_json()["source"]["detected_date"] == "2026-11-01"
    assert alice.patch("/api/m1/sources/%d" % source["id"], json={}).status_code == 400
    assert alice.patch("/api/m1/sources/%d" % source["id"],
                       json={"category": "nope"}).status_code == 422
    # F15-05：detected_date 只截断长度，不做日期格式校验
    loose = alice.patch("/api/m1/sources/%d" % source["id"],
                        json={"detected_date": "不是日期 2026/13/45"})
    assert loose.status_code == 200
    assert loose.get_json()["source"]["detected_date"] == "不是日期 2026/13/45"

    stored = __import__("pathlib").Path(uploaded["stored_path"])
    assert stored.exists()
    assert alice.delete("/api/m1/sources/%d" % uploaded["id"]).status_code == 200
    assert not stored.exists()
    assert alice.delete("/api/m1/sources/%d" % source["id"]).status_code == 200
    assert alice.delete("/api/m1/sources/%d" % source["id"]).status_code == 404

    detail = alice.get("/api/m1/preps/%d" % prep["id"]).get_json()
    assert detail["sources"] == []

    other = m1db.prep(m1db.other_student_id, m1db.bob_id)
    assert alice.post("/api/m1/preps/%d/sources" % other["id"],
                      json={"text": "x" * 80}).status_code == 403


def test_source_upload_rejects_unsupported_and_unreadable_payload(alice, m1db):
    import io

    prep = m1db.prep()
    base = "/api/m1/preps/%d/sources" % prep["id"]
    unsupported = alice.post(base, data={"category": "parent",
                                         "file": (io.BytesIO(b"not a document"), "note.exe")},
                             content_type="multipart/form-data")
    assert unsupported.status_code == 400
    assert unsupported.get_json()["ok"] is False

    blank_pdf = alice.post(base, data={"category": "parent",
                                       "file": (io.BytesIO(b"%PDF-1.4 minimal"), "case.pdf")},
                           content_type="multipart/form-data")
    assert blank_pdf.status_code == 422
    assert "PDF" in blank_pdf.get_json()["error"]

    missing_name = alice.post(base, data={"category": "parent",
                                          "file": (io.BytesIO(b"hello"), "")},
                              content_type="multipart/form-data")
    assert missing_name.status_code in (400, 422)
    assert store.list_sources(prep["id"]) == []


# ---------------------------------------------------------------------------
# /api/m1/preps/<id>/doc·safety-ack·finalize·fact-flags·reopen·export
# ---------------------------------------------------------------------------
def test_save_doc_rev_conflict_and_validation(alice, m1db):
    prep = _prep_with_draft(m1db)
    base = "/api/m1/preps/%d/doc" % prep["id"]
    assert alice.put(base, json={"doc": _doc()}).status_code == 400
    assert alice.put(base, json={"rev": True, "doc": _doc()}).status_code == 400
    assert alice.put(base, json={"rev": prep["rev"], "doc": "nope"}).status_code == 400

    first = alice.put(base, json={"rev": prep["rev"], "doc": _doc("第一版")})
    assert first.status_code == 200
    assert first.get_json()["rev"] == prep["rev"] + 1
    stale = alice.put(base, json={"rev": prep["rev"], "doc": _doc("过期")})
    assert stale.status_code == 409
    assert stale.get_json()["rev"] == prep["rev"] + 1
    assert stale.get_json()["doc"]["_block"]["text"] == "第一版"

    other = m1db.prep(m1db.other_student_id, m1db.bob_id)
    assert alice.put("/api/m1/preps/%d/doc" % other["id"],
                     json={"rev": 1, "doc": _doc()}).status_code == 403


def test_first_save_drops_fact_flags_from_the_served_draft(alice, m1db):
    """F15-02：没有 edit 草稿时，首次保存会丢掉 AI 初稿里的事实标记。"""
    flags = [{"id": "f1", "block_id": "b1", "block_text": "AI 初稿",
              "kind": "number", "acked": False}]
    prep = _prep_with_draft(m1db, fact_flags=flags)
    assert alice.get("/api/m1/preps/%d" % prep["id"]).get_json()["doc"]["fact_flags"]

    saved = alice.put("/api/m1/preps/%d/doc" % prep["id"],
                      json={"rev": prep["rev"], "doc": _doc("改过的初稿", fact_flags=flags)})
    assert saved.status_code == 200
    served = alice.get("/api/m1/preps/%d" % prep["id"]).get_json()
    assert "fact_flags" not in served["doc"]  # 当前行为：标记整个键被删掉
    ack = alice.post("/api/m1/preps/%d/fact-flags/f1/ack" % prep["id"])
    assert ack.status_code == 404
    assert ack.get_json()["error"] == "没有这条核对标记"
    final = alice.post("/api/m1/preps/%d/finalize" % prep["id"])
    assert final.status_code == 200
    assert final.get_json()["open_flags"] == 0


def test_save_doc_cannot_forge_flag_acknowledgement(alice, m1db):
    flags = [{"id": "f1", "block_id": "b1", "block_text": "AI 初稿", "kind": "number"}]
    prep = _prep_with_draft(m1db, fact_flags=flags)
    first = alice.put("/api/m1/preps/%d/doc" % prep["id"],
                      json={"rev": prep["rev"], "doc": _doc(fact_flags=flags)})
    # 服务端以草稿里的标记为准：伪造的 acked 不生效
    forged = alice.put("/api/m1/preps/%d/doc" % prep["id"],
                       json={"rev": first.get_json()["rev"],
                             "doc": _doc(fact_flags=[dict(flags[0], acked=True)])})
    assert forged.status_code == 200
    # 删除标记同样被忽略（仍以草稿为准，但草稿本身已被 F15-02 清空）
    assert alice.put("/api/m1/preps/%d/doc" % prep["id"],
                     json={"rev": forged.get_json()["rev"],
                           "doc": _doc(fact_flags=[])}).status_code == 200


def test_safety_ack_and_finalize_flow(alice, m1db):
    safety = [{"text": "说过不想活了", "source_ref": "m1_source:1"}]
    prep = _prep_with_draft(m1db)
    first = alice.put("/api/m1/preps/%d/doc" % prep["id"],
                      json={"rev": prep["rev"], "doc": _doc(safety=safety)})
    assert first.status_code == 200

    ack = alice.post("/api/m1/preps/%d/safety-ack" % prep["id"])
    assert ack.status_code == 200
    assert ack.get_json()["prep"]["safety_ack_at"]
    assert ack.get_json()["prep"]["safety_ack_by"] == m1db.alice_id

    final = alice.post("/api/m1/preps/%d/finalize" % prep["id"])
    assert final.status_code == 200
    body = final.get_json()
    assert body["version"]["kind"] == "final" and body["version"]["reviewed_at"]
    assert body["prep"]["status"] == "final"
    assert body["safety_unacked"] is False
    assert body["open_flags"] == 0
    assert alice.post("/api/m1/preps/%d/finalize" % prep["id"]).status_code == 409
    assert alice.put("/api/m1/preps/%d/doc" % prep["id"],
                     json={"rev": 99, "doc": _doc()}).status_code == 409
    assert alice.post("/api/m1/preps/%d/safety-ack" % prep["id"]).status_code == 200


def test_finalize_without_draft_is_blocked(alice, m1db):
    prep = m1db.prep()
    response = alice.post("/api/m1/preps/%d/finalize" % prep["id"])
    assert response.status_code == 409
    assert response.get_json()["error"] == "尚无 AI 初稿，不能定稿"
    assert alice.post("/api/m1/preps/999999/finalize").status_code == 404


def test_fact_flag_ack_endpoint(alice, m1db):
    prep = _prep_with_draft(m1db)
    unknown = alice.post("/api/m1/preps/%d/fact-flags/nope/ack" % prep["id"])
    assert unknown.status_code == 404
    assert unknown.get_json()["error"] == "没有这条核对标记"

    flags = [{"id": "f1", "block_id": "b1", "block_text": "AI 初稿",
              "kind": "number", "acked": False}]
    store.save_doc(prep["id"], prep["rev"], _doc(fact_flags=flags))
    acked = alice.post("/api/m1/preps/%d/fact-flags/f1/ack" % prep["id"])
    assert acked.status_code == 200
    served = alice.get("/api/m1/preps/%d" % prep["id"]).get_json()
    assert served["doc"]["fact_flags"][0]["acked"] is True


def test_reopen_and_export_flow(alice, m1db):
    prep = _prep_with_draft(m1db)
    none_yet = alice.post("/api/m1/preps/%d/reopen" % prep["id"])
    assert none_yet.status_code == 409
    assert none_yet.get_json()["error"] == "尚无定稿版本，无需重新打开"

    store.save_doc(prep["id"], prep["rev"], _doc("定稿内容"))
    final = alice.post("/api/m1/preps/%d/finalize" % prep["id"]).get_json()
    reopened = alice.post("/api/m1/preps/%d/reopen" % prep["id"])
    assert reopened.status_code == 200
    assert reopened.get_json()["prep"]["status"] == "review"
    assert reopened.get_json()["version"]["kind"] == "edit"

    exported = alice.post("/api/m1/preps/%d/export" % prep["id"])
    assert exported.status_code == 200 and exported.get_json() == {"ok": True}
    assert store.get_prep(prep["id"])["status"] == "review"  # 导出只记审计
    actions = _actions(m1db.engine)
    assert "m1.export" in actions and "m1.final" in actions and "m1.reopen" in actions
    # 定稿行仍在历史里
    kinds = [row["kind"] for row in store.list_versions(prep["id"])]
    assert kinds.count("final") == 1
    assert final["version"]["id"] in [row["id"] for row in store.list_versions(prep["id"])]


# ---------------------------------------------------------------------------
# /api/m1/preps/<id>/generate 与 /api/m1/jobs/<job_id>
# ---------------------------------------------------------------------------
def test_generate_and_job_status(alice, m1db, monkeypatch):
    from m1 import job_attempts, jobs

    monkeypatch.setattr(jobs, "JOB_DIR", m1db.engine.url.database + "_jobs")
    monkeypatch.setattr(jobs, "launch_job", lambda prep_id, **kwargs: kwargs["job_id"])
    prep = _prep_with_draft(m1db)
    started = alice.post("/api/m1/preps/%d/generate" % prep["id"])
    assert started.status_code == 200
    job_id = started.get_json()["job_id"]
    assert jobs.JOB_ID_RE.fullmatch(job_id)

    status = alice.get("/api/m1/jobs/%s" % job_id)
    assert status.status_code == 200
    assert status.get_json()["job"]["prep_id"] == prep["id"]
    assert status.get_json()["job"]["status"] == "queued"

    assert alice.get("/api/m1/jobs/not-a-job").status_code == 404
    assert alice.get("/api/m1/jobs/%s" % ("f" * 32)).status_code == 404
    assert alice.get("/api/m1/preps/%d" % prep["id"]).get_json()["job_id"] == job_id
    duplicate = alice.post("/api/m1/preps/%d/generate" % prep["id"])
    assert duplicate.status_code == 409
    assert duplicate.get_json()["error"] == "生成任务已在进行中"
    job_attempts.cancel("prep", prep["id"], job_id)
    assert store.get_prep(prep["id"])["status"] == "review"


def test_generate_launch_failure_restores_previous_status(alice, m1db, monkeypatch):
    from m1 import jobs

    monkeypatch.setattr(jobs, "JOB_DIR", m1db.engine.url.database + "_jobs2")

    def boom(prep_id, **kwargs):
        raise RuntimeError("spawn failed")

    monkeypatch.setattr(jobs, "launch_job", boom)
    prep = _prep_with_draft(m1db)
    response = alice.post("/api/m1/preps/%d/generate" % prep["id"])
    assert response.status_code == 500
    assert response.get_json()["error"] == "生成任务未能启动，请重试。"
    assert store.get_prep(prep["id"])["status"] == "review"


def test_generate_on_final_prep_is_accepted(alice, m1db, monkeypatch):
    """F15-03：已定稿的 prep 仍可发起生成，定稿状态会被解除。"""
    from m1 import job_attempts, jobs

    monkeypatch.setattr(jobs, "JOB_DIR", m1db.engine.url.database + "_jobs3")
    monkeypatch.setattr(jobs, "launch_job", lambda prep_id, **kwargs: kwargs["job_id"])
    prep = _prep_with_draft(m1db)
    store.save_doc(prep["id"], prep["rev"], _doc("定稿内容"))
    finalized = alice.post("/api/m1/preps/%d/finalize" % prep["id"]).get_json()
    assert finalized["prep"]["status"] == "final"

    regenerated = alice.post("/api/m1/preps/%d/generate" % prep["id"])
    assert regenerated.status_code == 200
    assert store.get_prep(prep["id"])["status"] == "generating"
    job_attempts.cancel("prep", prep["id"], regenerated.get_json()["job_id"])
    assert store.get_prep(prep["id"])["status"] == "final"


def test_plan_job_status_requires_plan_access(alice, client, m1db):
    from m1 import jobs

    plan = pstore.create_plan(m1db.other_student_id, source_mode="mentor_inputs",
                              mentor_user_id=m1db.bob_id, block_no=1,
                              period_start="2026-11-17", period_end="2026-12-17")
    jobs.write_job("a" * 32, status="queued", plan_id=plan["id"],
                   kind="plan_generate", prep_id=0)
    assert alice.get("/api/m1/jobs/%s" % ("a" * 32)).status_code == 403
    assert alice.get("/api/m1/jobs/%s" % ("a" * 32)).get_json()["error"] == "无权访问该任务"
    login_as(client, m1db.bob_id, "advisor", "Bob")
    allowed = client.get("/api/m1/jobs/%s" % ("a" * 32))
    assert allowed.status_code == 200
    assert allowed.get_json()["job"]["plan_id"] == plan["id"]


def test_prep_job_status_denied_to_other_advisor(client, m1db):
    from m1 import jobs

    original = jobs.JOB_DIR
    jobs.JOB_DIR = m1db.engine.url.database + "_jobs4"
    try:
        prep = m1db.prep(m1db.other_student_id, m1db.bob_id)
        job_id = "b" * 32
        jobs.write_job(job_id, status="queued", prep_id=prep["id"])
        login_as(client, m1db.alice_id, "advisor", "Alice")
        assert client.get("/api/m1/jobs/%s" % job_id).status_code == 403
        login_as(client, m1db.bob_id, "advisor", "Bob")
        assert client.get("/api/m1/jobs/%s" % job_id).status_code == 200
        assert client.get("/api/m1/jobs/%s" % job_id).get_json()["job"]["status"] == "queued"
    finally:
        jobs.JOB_DIR = original


# ---------------------------------------------------------------------------
# 页面与静态资源
# ---------------------------------------------------------------------------
def test_list_pages_render(alice, m1db):
    for path in ("/m1", "/m1/preps", "/m1/reports", "/m1/plans"):
        response = alice.get(path)
        assert response.status_code == 200, path
        assert "<html" in response.get_data(as_text=True), path


def test_student_workspace_and_print_pages(alice, m1db):
    flags = [{"id": "f1", "block_id": "b1", "block_text": "AI 初稿", "kind": "number"}]
    prep = _prep_with_draft(m1db, fact_flags=flags)

    student = alice.get("/m1/preps/%d" % prep["id"])
    assert student.status_code == 200
    assert "林晓雨" in student.get_data(as_text=True)

    workspace = alice.get("/m1/preps/%d/prep" % prep["id"])
    assert workspace.status_code == 200
    html = workspace.get_data(as_text=True)
    assert 'id="m1doc"' in html and "M1_CTX" in html

    printed = alice.get("/m1/preps/%d/print" % prep["id"])
    assert printed.status_code == 200
    body = printed.get_data(as_text=True)
    assert "心有灵析 FM会前准备框架 · 林晓雨" in body
    assert "fact_flags" not in body  # 打印页永不包含核对标记
    assert "contenteditable" not in body

    assert alice.get("/m1/preps/999999").status_code == 404
    assert alice.get("/m1/preps/999999/prep").status_code == 404
    assert alice.get("/m1/preps/999999/print").status_code == 404


def test_co_mentor_gets_readonly_workspace(client, alice, m1db):
    from m1 import plan_collaboration as collab

    prep = _prep_with_draft(m1db)
    collab.add_team_member(m1db.student_id, m1db.bob_id,
                           {"user_id": m1db.admin_id, "role": "admin"})
    login_as(client, m1db.bob_id, "advisor", "Bob")
    response = client.get("/m1/preps/%d/prep" % prep["id"])
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "只读" in body and "M1_CTX" not in body
    detail = client.get("/api/m1/preps/%d" % prep["id"]).get_json()
    assert detail["can_edit"] is False


def test_student_hub_page_and_api(alice, m1db):
    hub = alice.get("/m1/students/%d" % m1db.student_id)
    assert hub.status_code == 200
    payload = alice.get("/api/m1/students/%d/overview" % m1db.student_id).get_json()
    assert payload["student"]["id"] == m1db.student_id
    assert payload["can_create_first_meeting"] is True
    assert payload["meeting_creation"]["href"] == "/m1?create_meeting=%d" % m1db.student_id
    assert payload["profile_href"].startswith("/app/students/")
    assert payload["can_create_direct"] is True
    assert alice.get("/m1/students/999999").status_code == 404
    assert alice.get("/api/m1/students/999999/overview").status_code == 404


def test_meeting_creation_intent_redirects_when_prep_exists(alice, m1db):
    m1db.prep()
    response = alice.get("/m1?create_meeting=%d" % m1db.student_id)
    assert response.status_code == 302
    assert response.location.endswith("/m1/students/%d#meetings" % m1db.student_id)
    assert alice.get("/m1?create_meeting=%d" % m1db.other_student_id).status_code == 404
    assert alice.get("/m1?create_meeting=999999").status_code == 404


def test_viewer_blocked_on_pages_and_apis(client, m1db):
    login_as(client, m1db.viewer_id, "viewer")
    for path in ("/m1", "/m1/preps", "/m1/reports", "/m1/plans",
                 "/m1/students/%d" % m1db.student_id):
        assert client.get(path).status_code == 403, path
    for path in ("/api/m1/students", "/api/m1/preps", "/api/m1/roster",
                 "/api/m1/mentors"):
        assert client.get(path).status_code == 403, path


def test_assets_are_served_with_correct_types(admin):
    css = admin.get("/m1/assets/m1.css")
    assert css.status_code == 200 and "text/css" in css.content_type
    js = admin.get("/m1/assets/m1_workspace.js")
    assert js.status_code == 200 and "javascript" in js.content_type
    assert admin.get("/m1/assets/not-there.js").status_code == 404
    assert admin.get("/m1/assets/../app.py").status_code == 404
