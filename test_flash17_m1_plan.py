"""Flash 17：M1 计划撰写与交付（34 条路由 / 36 条方法行）的接口审计。

只使用合成学生、计划、版本与文件；每个测试用 m1db 的临时 SQLite。
断言按当前实现固定行为；标了 F17-xx 的用例在修复后需要一起改。
"""
from __future__ import annotations

import copy
import io

import pytest
from flask import Flask
from sqlalchemy import select
from sqlalchemy.orm import Session

import app_utils
import growth_talk_store as gt
import m1.plan_store as pstore
from m1 import plan_activity_proposals as proposals
from app_utils import BASE_DIR
from test_m1_pipeline import _login
from test_m1_store import m1db  # noqa: F401  pytest fixture
from test_m1dp_api import _internal_doc
from test_m1dp_pages_internal import _plan_with_internal
from test_m1dp_pages_parent import _parent_doc, _with_parent
from test_m1dp_store import _create, _goal, _published_prep

AUTO_PRINT = "addEventListener('load'"

INVENTORY = {
    "/api/m1/plan-files/<int:file_id>": {"DELETE"},
    "/api/m1/plans": {"GET", "POST"},
    "/api/m1/plans/<int:plan_id>": {"GET", "PATCH", "DELETE"},
    "/api/m1/plans/<int:plan_id>/activity-proposals": {"POST"},
    "/api/m1/plans/<int:plan_id>/activity-proposals/<proposal_id>": {"GET"},
    "/api/m1/plans/<int:plan_id>/activity-proposals/<proposal_id>/accept": {"POST"},
    "/api/m1/plans/<int:plan_id>/activity-proposals/<proposal_id>/cancel": {"POST"},
    "/api/m1/plans/<int:plan_id>/approve": {"POST"},
    "/api/m1/plans/<int:plan_id>/brief": {"PUT"},
    "/api/m1/plans/<int:plan_id>/brief/confirm": {"POST"},
    "/api/m1/plans/<int:plan_id>/brief/extract": {"POST"},
    "/api/m1/plans/<int:plan_id>/durations": {"PUT"},
    "/api/m1/plans/<int:plan_id>/extract-inputs": {"POST"},
    "/api/m1/plans/<int:plan_id>/files": {"POST"},
    "/api/m1/plans/<int:plan_id>/generate": {"POST"},
    "/api/m1/plans/<int:plan_id>/goals": {"PUT"},
    "/api/m1/plans/<int:plan_id>/goals/<code>/fill": {"POST"},
    "/api/m1/plans/<int:plan_id>/inputs": {"PUT"},
    "/api/m1/plans/<int:plan_id>/internal": {"PUT"},
    "/api/m1/plans/<int:plan_id>/parent": {"PUT"},
    "/api/m1/plans/<int:plan_id>/parent/confirm": {"POST"},
    "/api/m1/plans/<int:plan_id>/parent/export": {"POST"},
    "/api/m1/plans/<int:plan_id>/parent/generate": {"POST"},
    "/api/m1/plans/<int:plan_id>/personal": {"PUT"},
    "/api/m1/plans/<int:plan_id>/personal/summary": {"POST"},
    "/api/m1/plans/<int:plan_id>/read-report": {"POST"},
    "/api/m1/plans/<int:plan_id>/regenerate": {"POST"},
    "/api/m1/plans/<int:plan_id>/reopen": {"POST"},
    "/api/m1/plans/<int:plan_id>/versions": {"GET"},
    "/api/m1/plans/eligible": {"GET"},
    "/m1/plans/<int:plan_id>": {"GET"},
    "/m1/plans/<int:plan_id>/parent/print": {"GET"},
    "/m1/plans/<int:plan_id>/print": {"GET"},
    "/m1/plans/<int:plan_id>/sessions/<int:session_no>/print": {"GET"},
}


@pytest.fixture()
def client(m1db, tmp_path, monkeypatch):  # noqa: F811
    from blueprints import m1 as m1_api
    from blueprints import m1_plan

    pstore.ensure_tables(m1db.engine)
    monkeypatch.setattr(pstore, "_UPLOAD_ROOT", tmp_path / "m1_plans")
    monkeypatch.setattr(app_utils, "_SESSION_USER_CACHE", {})
    app = Flask(__name__, template_folder=str(BASE_DIR / "templates"))
    app.secret_key = "test-secret"
    app.config["TESTING"] = True
    app.register_blueprint(m1_api.bp)
    app.register_blueprint(m1_plan.bp)
    yield app.test_client()
    app_utils._SESSION_USER_CACHE.clear()


def _mentor(client, db):
    _login(client, db.alice_id, "advisor", "Alice")


def _root(plan_id):
    return "/api/m1/plans/%d" % plan_id


def _multipart(filename, data):
    return {"file": (io.BytesIO(data), filename)}


def _field(text):
    return {"text": text, "src": "ai"}


def _brief():
    return {
        "learning_need": {"text": "在小组里说出一次不同意见", "provenance": "mentor",
                          "use_for_teaching": True, "disclosure": "parent_safe"},
        "current_situation": {"text": "分工时先点头，回家才说", "provenance": "mentor",
                              "use_for_teaching": True, "disclosure": "internal_only"},
        "current_response": {"text": "被追问时会沉默", "provenance": "mentor",
                             "use_for_teaching": True, "disclosure": "internal_only"},
    }


def _fake_launch(monkeypatch, calls=None):
    from m1 import plan_jobs

    calls = calls if calls is not None else []

    def launch(plan_id, kind, **kwargs):
        calls.append(kind)
        return "flash17-job"

    monkeypatch.setattr(plan_jobs, "launch_job", launch)
    return calls


# ---------------------------------------------------------------------------
# 路由表与鉴权
# ---------------------------------------------------------------------------
def test_route_map_matches_inventory(client):
    rules = {}
    for rule in client.application.url_map.iter_rules():
        if rule.rule in INVENTORY:
            rules.setdefault(rule.rule, set()).update(rule.methods - {"HEAD", "OPTIONS"})
    assert rules == INVENTORY


def test_anonymous_is_401_json_even_on_pages(client):
    for path in ("/api/m1/plans", "/api/m1/plans/eligible",
                 "/m1/plans/1", "/m1/plans/1/print",
                 "/m1/plans/1/parent/print", "/m1/plans/1/sessions/1/print"):
        res = client.get(path)
        assert res.status_code == 401, path
        assert res.get_json()["error"] == "请先登录"


def test_viewer_and_front_are_blocked(client, m1db):
    prep, report = _published_prep(m1db)
    plan = _create(m1db, prep, report)
    front_id = m1db.user("front", "", "front-desk")
    for role, user_id in (("viewer", m1db.viewer_id), ("front", front_id)):
        _login(client, user_id, role)
        api = client.get("/api/m1/plans")
        assert api.status_code == 403, role
        assert api.get_json()["error"] == "当前账号没有心有灵析权限"
        assert client.get(_root(plan["id"])).status_code == 403
        assert client.get("/m1/plans/%d" % plan["id"]).status_code == 403


def test_method_matrix(client, m1db):
    prep, report = _published_prep(m1db)
    plan = _create(m1db, prep, report)
    _mentor(client, m1db)

    head = client.head("/api/m1/plans")
    assert head.status_code == 200 and head.get_data() == b""
    options = client.options("/api/m1/plans")
    assert {"GET", "HEAD", "OPTIONS"} <= set(options.headers["Allow"].split(", "))
    assert client.post("/api/m1/plans/%d" % plan["id"], json={}).status_code == 405
    assert client.put("/api/m1/plans/eligible", json={}).status_code == 405


# ---------------------------------------------------------------------------
# 列表 / 可选学生 / 新建
# ---------------------------------------------------------------------------
def test_plan_list_scope_and_payload(client, m1db):
    prep, report = _published_prep(m1db)
    plan = _create(m1db, prep, report)
    _mentor(client, m1db)

    body = client.get("/api/m1/plans?scope=mine").get_json()
    assert body["ok"] and [row["id"] for row in body["plans"]] == [plan["id"]]
    row = body["plans"][0]
    assert {"team", "next", "status_label", "student_name"} <= set(row)
    assert set(row["team"]) == {"primaries", "co_mentors"}
    assert [item["user_id"] for item in row["team"]["primaries"]] == [m1db.alice_id]
    assert row["next"] == {"label": "继续发展计划", "hash": "#step=inputs"}
    assert client.get("/api/m1/plans?scope=all").get_json()["plans"]
    bad = client.get("/api/m1/plans?scope=everyone")
    assert bad.status_code == 400 and "mine 或 all" in bad.get_json()["error"]


def test_eligible_source_modes(client, m1db):
    prep, _report = _published_prep(m1db)
    _mentor(client, m1db)

    report_rows = client.get("/api/m1/plans/eligible").get_json()["students"]
    assert [row["prep_id"] for row in report_rows] == [prep["id"]]
    direct = client.get("/api/m1/plans/eligible?source_mode=mentor_inputs").get_json()
    assert {row["student_id"] for row in direct["students"]} == {
        m1db.student_id, m1db.incomplete_student_id}
    assert direct["students"][0]["mentor_user_id"] == m1db.alice_id
    bad = client.get("/api/m1/plans/eligible?source_mode=other")
    assert bad.status_code == 400


def test_create_report_plan_and_validation(client, m1db, monkeypatch):
    monkeypatch.setattr("m1.plan_jobs.launch_job", lambda *a, **kw: "a" * 32)
    prep, report = _published_prep(m1db)
    _mentor(client, m1db)
    payload = {"student_id": m1db.student_id, "prep_id": prep["id"], "block_no": 1,
               "period_start": "2026-11-17", "period_end": "2026-12-15", "wb_grade": 9}
    assert client.post("/api/m1/plans", json=payload).status_code == 400
    payload["authorized_report_rev"] = report["rev"]
    res = client.post("/api/m1/plans", json=payload)
    assert res.status_code == 201, res.get_json()
    plan = res.get_json()["plan"]
    assert plan["status"] == "inputs" and plan["report_version_id"] == report["current_version_id"]
    with Session(m1db.engine) as sess:
        actions = [row.action for row in sess.scalars(select(gt.AuditLog))]
    assert "m1.plan_create" in actions

    assert client.post("/api/m1/plans", json=payload).status_code == 400       # 同 Block
    assert client.post("/api/m1/plans", json={"block_no": 2}).status_code == 400  # 缺字段
    mismatch = dict(payload, block_no=2, student_id=m1db.other_student_id)
    assert client.post("/api/m1/plans", json=mismatch).status_code == 400
    assert client.post("/api/m1/plans",
                       json=dict(payload, block_no=3, wb_grade=4)).status_code == 400
    empty_prep = m1db.prep()
    import m1.report_store as rstore
    rstore.get_or_create_report(empty_prep["id"], m1db.alice_id)
    assert client.post("/api/m1/plans", json=dict(
        payload, prep_id=empty_prep["id"], block_no=4)).status_code == 409


def test_create_direct_plan_permissions(client, m1db):
    _mentor(client, m1db)
    ok = client.post("/api/m1/plans", json={
        "source_mode": "mentor_inputs", "student_id": m1db.student_id, "block_no": 1,
        "period_start": "2026-09-01", "period_end": "2026-12-01"})
    assert ok.status_code == 201, ok.get_json()
    assert ok.get_json()["plan"]["source_mode"] == "mentor_inputs"
    assert set(ok.get_json()["next_action"]) == {"action", "href", "blockers"}

    assert client.post("/api/m1/plans", json={
        "source_mode": "mentor_inputs", "student_id": m1db.student_id, "block_no": 2,
        "mentor_user_id": m1db.bob_id}).status_code == 403
    assert client.post("/api/m1/plans", json={
        "source_mode": "mentor_inputs", "student_id": 9999, "block_no": 1}).status_code == 404
    assert client.post("/api/m1/plans", json={
        "source_mode": "mentor_inputs", "student_id": "x", "block_no": 1}).status_code == 400
    assert client.post("/api/m1/plans", json={
        "source_mode": "mentor_inputs", "student_id": m1db.student_id, "block_no": 3,
        "prep_id": 1}).status_code == 400
    assert client.post("/api/m1/plans", json={
        "source_mode": "unknown", "student_id": m1db.student_id,
        "block_no": 4}).status_code == 400

    _login(client, m1db.admin_id, "admin")
    assigned = client.post("/api/m1/plans", json={
        "source_mode": "mentor_inputs", "student_id": m1db.student_id, "block_no": 4,
        "period_start": "2026-09-01", "period_end": "2026-12-01",
        "mentor_user_id": m1db.bob_id})
    assert assigned.status_code == 201, assigned.get_json()
    assert assigned.get_json()["plan"]["mentor_user_id"] == m1db.bob_id


# ---------------------------------------------------------------------------
# 详情 / 表头 / 旧版整段写
# ---------------------------------------------------------------------------
def test_detail_payload_contract(client, m1db):
    prep, report = _published_prep(m1db)
    plan = _create(m1db, prep, report)
    _mentor(client, m1db)
    body = client.get(_root(plan["id"])).get_json()
    assert body["ok"] is True
    assert {"plan", "job_id", "next_action", "goals", "personal", "internal", "parent",
            "parent_stale", "parent_family", "report", "can_generate", "can_edit",
            "can_approve", "can_manage_team", "collaboration", "wb", "abilities",
            "fixed", "platforms", "versions"} <= set(body)
    assert body["internal"] is None and body["parent"] is None
    assert body["can_edit"] and body["can_approve"] and body["can_manage_team"] is False
    assert body["personal"]["files"] == [] and body["versions"] == []

    _login(client, m1db.bob_id, "advisor", "Bob")
    assert client.get(_root(plan["id"])).status_code == 404
    assert client.get(_root(9999)).status_code == 404


def test_header_patch_contract(client, m1db):
    plan, _doc = _new_review_plan(m1db)
    _mentor(client, m1db)
    res = client.patch(_root(plan["id"]), json={"rev": plan["rev"], "block_no": 2,
                                                "credits": "4"})
    assert res.status_code == 200, res.get_json()
    assert res.get_json()["plan"]["block_no"] == 2
    assert res.get_json()["plan"]["credits"] == "4"
    rev = res.get_json()["plan"]["rev"]
    assert client.patch(_root(plan["id"]), json={"credits": "5"}).status_code == 400
    assert client.patch(_root(plan["id"]), json={"rev": rev}).status_code == 400
    assert client.patch(_root(plan["id"]),
                        json={"rev": rev, "block_no": 0}).status_code == 400
    assert client.patch(_root(plan["id"]),
                        json={"rev": plan["rev"], "credits": "5"}).status_code == 409

    approved = client.post(_root(plan["id"]) + "/approve", json={"rev": rev})
    assert approved.status_code == 200, approved.get_json()
    res = client.patch(_root(plan["id"]),
                       json={"rev": approved.get_json()["plan"]["rev"], "credits": "6"})
    assert res.status_code == 409
    assert "重新打开" in res.get_json()["error"]


def test_legacy_goals_inputs_personal(client, m1db):
    prep, report = _published_prep(m1db)
    plan = _create(m1db, prep, report)
    _mentor(client, m1db)
    root = _root(plan["id"])

    res = client.put(root + "/goals", json={"rev": plan["rev"], "goals": [_goal()]})
    assert res.status_code == 200 and res.get_json()["goals"][0]["name"] == "反刍思维管理"
    rev = res.get_json()["plan"]["rev"]
    assert client.put(root + "/goals", json={"rev": rev, "goals": [
        {"code": "R9.9", "goal": {"text": "x", "src": "mentor"}}]}).status_code == 400
    assert client.put(root + "/goals", json={"rev": rev, "goals": "x"}).status_code == 400
    assert client.put(root + "/goals", json={"rev": rev}).status_code == 400

    res = client.put(root + "/inputs", json={"rev": rev, "strengths": "愿意开口"})
    assert res.status_code == 200
    assert res.get_json()["plan"]["inputs"]["strengths"] == {"text": "愿意开口", "src": "edited"}
    rev = res.get_json()["plan"]["rev"]
    assert client.put(root + "/inputs", json={"rev": rev}).status_code == 400
    assert client.put(root + "/inputs",
                      json={"rev": rev, "inputs": {"needs": "需要练习"}}).status_code == 200
    rev = pstore.get_plan(plan["id"])["rev"]

    res = client.put(root + "/personal", json={"rev": rev, "notes": "家长希望多练习"})
    assert res.status_code == 200
    rev = res.get_json()["plan"]["rev"]
    assert client.put(root + "/personal", json={"rev": rev}).status_code == 400
    assert client.put(root + "/personal",
                      json={"rev": rev, "summary": 5}).status_code == 400
    res = client.put(root + "/personal", json={"rev": rev, "personal": {"summary": "总结"}})
    assert res.status_code == 200
    assert res.get_json()["plan"]["personal"]["summary"] == {"text": "总结", "src": "edited"}


def test_brief_durations_and_extract(client, m1db, monkeypatch):
    calls = _fake_launch(monkeypatch)
    _mentor(client, m1db)
    plan = client.post("/api/m1/plans", json={
        "source_mode": "mentor_inputs", "student_id": m1db.student_id, "block_no": 1,
        "period_start": "2026-09-01", "period_end": "2026-12-01"}).get_json()["plan"]
    root = _root(plan["id"])

    assert client.post(root + "/brief/confirm", json={"rev": plan["rev"]}).status_code == 400
    res = client.put(root + "/brief", json={"rev": plan["rev"],
                                            "teaching_brief": _brief()})
    assert res.status_code == 200, res.get_json()
    assert res.get_json()["plan"]["brief_revision"] == 1
    rev = res.get_json()["plan"]["rev"]
    assert client.put(root + "/brief", json={"rev": rev, "teaching_brief": "x"}).status_code == 400
    assert client.post(root + "/brief/confirm", json={"rev": "1"}).status_code == 400
    res = client.post(root + "/brief/confirm", json={"rev": rev})
    assert res.status_code == 200, res.get_json()
    assert res.get_json()["plan"]["brief_confirmed_revision"] == 1
    rev = res.get_json()["plan"]["rev"]

    assert client.put(root + "/durations",
                      json={"rev": rev, "session_durations": [60, 60]}).status_code == 400
    res = client.put(root + "/durations",
                     json={"rev": rev, "session_durations": [45, 60, 75]})
    assert res.status_code == 200 and res.get_json()["plan"]["session_durations"] == [45, 60, 75]
    rev = res.get_json()["plan"]["rev"]

    assert client.post(root + "/extract-inputs", json={"rev": "x"}).status_code == 400
    assert client.post(root + "/extract-inputs", json={"rev": rev + 5}).status_code == 409
    assert client.post(root + "/extract-inputs", json={"rev": rev}).status_code == 202
    assert client.post(root + "/brief/extract", json={"rev": rev}).status_code == 202
    assert calls == ["plan_brief", "plan_brief"]


def test_internal_save_approve_and_legacy_lock(client, m1db):
    plan, doc = _new_review_plan(m1db)
    _mentor(client, m1db)
    edited = copy.deepcopy(doc)
    edited["overview"] = _field("新的总览")
    res = client.put(_root(plan["id"]) + "/internal", json={"rev": plan["rev"], "doc": edited})
    assert res.status_code == 200, res.get_json()
    assert res.get_json()["plan"]["current_version_id"] == res.get_json()["version_id"]
    assert client.put(_root(plan["id"]) + "/internal",
                      json={"rev": res.get_json()["rev"], "doc": {"sessions": []}}).status_code == 400
    assert client.put(_root(plan["id"]) + "/internal",
                      json={"rev": res.get_json()["rev"]}).status_code == 400

    approve = client.post(_root(plan["id"]) + "/approve", json={"rev": res.get_json()["rev"]})
    assert approve.status_code == 200, approve.get_json()
    approved_rev = approve.get_json()["plan"]["rev"]

    # 已批准的内部版不许被旧版整份保存覆盖：必须重新打开后再改。
    blocked = client.put(_root(plan["id"]) + "/internal",
                         json={"rev": approved_rev, "doc": edited})
    assert blocked.status_code == 409
    assert "重新打开" in blocked.get_json()["error"]
    assert pstore.get_plan(plan["id"])["rev"] == approved_rev

    res = client.post(_root(plan["id"]) + "/reopen", json={"rev": approved_rev})
    assert res.status_code == 200 and res.get_json()["plan"]["status"] == "review"

    after = client.put(_root(plan["id"]) + "/internal",
                       json={"rev": res.get_json()["plan"]["rev"], "doc": edited})
    assert after.status_code == 200, after.get_json()


def test_parent_save_confirm_export(client, m1db):
    plan = _with_parent(m1db, _parent_doc(seen=(True, True)))
    _mentor(client, m1db)
    root = _root(plan["id"])

    doc = _parent_doc(seen=(True, True))
    doc["intro"] = _field("改过的开场")
    res = client.put(root + "/parent", json={"rev": plan["rev"], "doc": doc})
    assert res.status_code == 200, res.get_json()
    assert res.get_json()["plan"]["parent_status"] == "draft"
    assert res.get_json()["blocking"] == []
    rev = res.get_json()["rev"]
    assert client.put(root + "/parent", json={"rev": rev, "doc": {}}).status_code == 400
    assert client.put(root + "/parent", json={"doc": doc}).status_code == 400

    assert client.post(root + "/parent/export", json={"rev": rev}).status_code == 409
    confirm = client.post(root + "/parent/confirm", json={"rev": rev})
    assert confirm.status_code == 200, confirm.get_json()
    assert confirm.get_json()["plan"]["parent_status"] == "confirmed"
    export = client.post(root + "/parent/export",
                         json={"rev": confirm.get_json()["plan"]["rev"]})
    assert export.status_code == 200, export.get_json()
    assert export.get_json()["plan"]["parent_status"] == "exported"
    assert export.get_json()["print_url"] == "/m1/plans/%d/parent/print" % plan["id"]


def test_parent_save_before_internal_approval(client, m1db):
    plan, _doc = _new_review_plan(m1db)
    _mentor(client, m1db)
    # 家长版保存要求先由生成任务产出家长版版本，不能凭接口凭空写入。
    res = client.put(_root(plan["id"]) + "/parent",
                     json={"rev": plan["rev"], "doc": _parent_doc()})
    assert res.status_code == 409
    assert res.get_json()["error"] == "家长版还没有生成"
    assert pstore.get_plan(plan["id"])["parent_status"] == "none"


# ---------------------------------------------------------------------------
# 文件
# ---------------------------------------------------------------------------
def test_file_upload_and_delete(client, m1db):
    prep, report = _published_prep(m1db)
    plan = _create(m1db, prep, report)
    _mentor(client, m1db)
    path = _root(plan["id"]) + "/files"

    assert client.post(path, data={}).status_code == 400
    assert client.post(path, data=_multipart("a.md", b"x")).status_code == 400
    assert client.post(path, data=_multipart(
        "big.txt", b"x" * (10 * 1024 * 1024 + 1))).status_code == 400
    saved = client.post(path, data=_multipart("记录.txt", "会议记录：学生状态稳定。".encode()))
    assert saved.status_code == 201, saved.get_json()
    public = saved.get_json()["file"]
    assert set(public) == {"id", "filename", "text_status", "size", "created_at"}
    assert "text" not in public
    stored = pstore.get_file(public["id"])["stored_path"]

    detail = client.get(_root(plan["id"])).get_json()
    assert detail["personal"]["files"][0]["id"] == public["id"]

    assert client.delete("/api/m1/plan-files/9999").status_code == 404
    assert client.delete("/api/m1/plan-files/%d" % public["id"]).status_code == 200
    assert pstore.get_file(public["id"]) is None
    import os
    assert not os.path.exists(stored)


def test_file_upload_reports_extraction_errors(client, m1db):
    """F17-01 回归：解析失败要回 4xx 中文原因，不能是 500。"""
    prep, report = _published_prep(m1db)
    plan = _create(m1db, prep, report)
    _mentor(client, m1db)
    path = _root(plan["id"]) + "/files"

    broken = client.post(path, data=_multipart("report.pdf", b"not a pdf"))
    assert broken.status_code == 422, broken.get_json()
    assert broken.get_json()["ok"] is False
    assert "PDF 无法读取" in broken.get_json()["error"]
    assert pstore.list_files(plan["id"]) == []

    blank = client.post(path, data=_multipart("empty.txt", b"   "))
    assert blank.status_code == 422
    assert "没有读取到正文" in blank.get_json()["error"]


# ---------------------------------------------------------------------------
# AI 生成
# ---------------------------------------------------------------------------
def test_generate_blockers_and_launch(client, m1db, monkeypatch):
    calls = _fake_launch(monkeypatch)
    plan, _doc = _new_review_plan(m1db)
    _mentor(client, m1db)
    root = _root(plan["id"])

    res = client.post(root + "/generate", json={})
    assert res.status_code == 409, res.get_json()
    assert any("学生资料还是空的" in item for item in res.get_json()["blockers"])
    assert res.get_json()["next_action"]["action"]

    pstore.save_inputs_ai(plan["id"], {"strengths": "愿意开口", "needs": "",
                                       "context": "", "interests": ""})
    res = client.post(root + "/generate", json={})
    assert res.status_code == 202, res.get_json()
    assert res.get_json()["job_id"] == "flash17-job"
    assert calls == ["plan_generate"]

    assert client.post(root + "/generate", json={}).status_code == 409  # 生成中


def test_job_endpoints_contract(client, m1db, monkeypatch):
    calls = _fake_launch(monkeypatch)
    plan, _doc = _new_review_plan(m1db)
    _mentor(client, m1db)
    root = _root(plan["id"])

    assert client.post(root + "/goals/R9.9/fill", json={"rev": plan["rev"]}).status_code == 404
    assert client.post(root + "/goals/R2.2/fill", json={"rev": plan["rev"]}).status_code == 202
    assert client.post(root + "/personal/summary", json={}).status_code == 400
    pstore.save_personal(plan["id"], pstore.get_plan(plan["id"])["rev"], "家长希望多练习")
    assert client.post(root + "/personal/summary", json={}).status_code == 202
    assert client.post(root + "/read-report", json={}).status_code == 202
    assert client.post(root + "/regenerate", json={"section": "9"}).status_code == 400
    assert client.post(root + "/regenerate", json={"section": "overview"}).status_code == 202
    assert client.post(root + "/parent/generate", json={}).status_code == 409
    assert calls == ["plan_goal", "plan_personal", "plan_inputs", "plan_regen"]


def test_read_report_and_parent_generate_after_approval(client, m1db, monkeypatch):
    calls = _fake_launch(monkeypatch)
    plan = _approved_plan(m1db)
    _mentor(client, m1db)
    root = _root(plan["id"])
    assert client.post(root + "/read-report", json={}).status_code == 409
    assert client.post(root + "/parent/generate", json={}).status_code == 202
    assert calls == ["plan_parent"]
    assert pstore.get_plan(plan["id"])["parent_status"] == "generating"


# ---------------------------------------------------------------------------
# 活动建议
# ---------------------------------------------------------------------------
def test_activity_proposals_contract(client, m1db, monkeypatch):
    calls = _fake_launch(monkeypatch)
    plan, doc = _new_review_plan(m1db)
    pstore.save_inputs_ai(plan["id"], {"strengths": "愿意开口", "needs": "",
                                       "context": "", "interests": ""})
    plan = pstore.get_plan(plan["id"])
    _mentor(client, m1db)
    root = _root(plan["id"])
    version_id = plan["current_version_id"]

    assert client.post(root + "/activity-proposals",
                       json={}).status_code == 400
    res = client.post(root + "/activity-proposals",
                      json={"rev": plan["rev"], "source_version_id": version_id,
                            "activity_id": "s1a1"})
    assert res.status_code == 202, res.get_json()
    assert calls == ["plan_activity_proposal"]

    created = proposals.create(plan["id"], plan["rev"], version_id, "s1a1",
                               candidate={"minutes": 10, "input_refs": []},
                               checks=[], manifest={}, actor_id=m1db.alice_id)
    assert client.get(root + "/activity-proposals/nope").status_code == 404
    got = client.get(root + "/activity-proposals/" + created["id"])
    assert got.status_code == 200 and got.get_json()["proposal"]["status"] == "pending"
    assert client.post(root + "/activity-proposals/%s/accept" % created["id"],
                       json={"rev": plan["rev"]}).status_code == 400
    assert client.post(root + "/activity-proposals/%s/accept" % created["id"],
                       json={"rev": plan["rev"], "source_version_id": version_id,
                             "activity_id": "s1a1"}).status_code == 400
    cancel = client.post(root + "/activity-proposals/%s/cancel" % created["id"])
    assert cancel.status_code == 200
    assert cancel.get_json()["proposal"]["status"] == "cancelled"
    assert client.post(root + "/activity-proposals/%s/cancel" % created["id"]).status_code == 409
    assert client.post(root + "/activity-proposals/%s/accept" % created["id"],
                       json={"rev": plan["rev"], "source_version_id": version_id,
                             "activity_id": "s1a1"}).status_code == 409


# ---------------------------------------------------------------------------
# 页面与打印
# ---------------------------------------------------------------------------
def test_plan_page_rendering(client, m1db, monkeypatch):
    import m1.store as store
    plan, _doc = _new_review_plan(m1db)
    _mentor(client, m1db)
    body = client.get("/m1/plans/%d" % plan["id"]).get_data(as_text=True)
    assert 'data-step="inputs"' in body and 'data-step="parent"' in body
    assert 'data-step1="1"' in body and 'data-step2="1"' in body
    assert "window.M1_PLAN" in body

    monkeypatch.setattr(store, "_sees_all_students", lambda user: True)
    _login(client, m1db.bob_id, "advisor", "Bob")
    body = client.get("/m1/plans/%d" % plan["id"]).get_data(as_text=True)
    assert 'data-step1="0"' in body and 'data-step2="0"' in body
    assert client.get("/m1/plans/9999").status_code == 404


def test_print_pages(client, m1db):
    plan = _approved_plan(m1db)
    _mentor(client, m1db)
    pid = plan["id"]
    assert client.get("/m1/plans/%d/print" % pid).status_code == 200
    assert client.get("/m1/plans/%d/parent/print" % pid).status_code == 404
    assert AUTO_PRINT in client.get("/m1/plans/%d/print?print=1" % pid).get_data(as_text=True)

    doc = _parent_doc(seen=(True, True))
    version = pstore.add_version(pid, part="parent", kind="ai_draft", doc=doc,
                                 source_version_id=plan["current_version_id"])
    pstore.finish_generation(pid, "parent", version_id=version["id"])
    body = client.get("/m1/plans/%d/parent/print" % pid).get_data(as_text=True)
    assert "· 草稿" in body
    assert AUTO_PRINT not in body

    confirmed = pstore.confirm_parent(pid, m1db.alice_id)
    body = client.get("/m1/plans/%d/parent/print?print=1" % pid).get_data(as_text=True)
    assert confirmed["parent_status"] == "confirmed"
    assert "· 草稿" not in body
    assert AUTO_PRINT in body


def test_session_print_contract(client, m1db):
    plan, _doc = _new_review_plan(m1db)
    _mentor(client, m1db)
    pid = plan["id"]
    base = "/m1/plans/%d/sessions/%%d/print" % pid

    assert client.get(base % 4).status_code == 404
    assert client.get(base % 1).status_code == 200
    partial = client.get(base % 1 + "?expected_rev=1")
    assert partial.status_code == 400 and "打印参数不完整" in partial.get_data(as_text=True)
    stale = client.get(base % 1 + "?expected_rev=1&version_id=1")
    assert stale.status_code == 409
    ok = client.get(base % 1 + "?expected_rev=%d&version_id=%d"
                    % (plan["rev"], plan["current_version_id"]))
    assert ok.status_code == 200
    assert AUTO_PRINT not in ok.get_data(as_text=True)
    assert client.get(base % 1 + "?print=1").get_data(as_text=True).count(AUTO_PRINT) == 1

    pstore.begin_generation(plan["id"], "internal")
    generating = client.get(base % 1 + "?expected_rev=%d&version_id=%d"
                            % (plan["rev"], plan["current_version_id"]))
    assert generating.status_code == 409
    assert "正在更新" in generating.get_data(as_text=True)


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------
def _new_review_plan(db):
    """带锁定目标与内部版初稿、处于待批准状态的报告型计划。"""
    return _plan_with_internal(db), _internal_doc()


def _approved_plan(db):
    plan, _doc = _new_review_plan(db)
    pstore.approve(plan["id"], db.alice_id)
    return pstore.get_plan(plan["id"])


def _drafted_prep(db):
    import m1.report_store as rstore
    prep = db.prep()
    report = rstore.get_or_create_report(prep["id"], db.alice_id)
    rstore.add_version(report["id"], y4_ratings={}, evidence=[], ai_doc={},
                       doc={}, checks=[], manifest={}, status="ai_draft")
    return prep, rstore.get_report(prep["id"])
