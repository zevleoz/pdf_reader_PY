# -*- coding: utf-8 -*-
"""Stage6 Brief A：问卷题库壳页。

页面组件本身没有前端测试运行器，因此这里做两件事：
1. 用隔离的临时 SQLite 验证页面依赖的题库接口契约（列表带 schema、启停、旧页权限）。
2. 对页面源码做最少量的契约检查（接口地址、角色门槛、分组文案、失败不改状态）。

不触碰 data/y4_students.db，不启动服务器，不发真实 AI 请求。
"""
from __future__ import annotations

import datetime
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event

import app_utils
import db as _db
import questionnaire_store as qs

REPO_ROOT = Path(__file__).resolve().parent
PAGE = REPO_ROOT / "frontend" / "src" / "pages" / "QuestionnaireBank.tsx"
PASSWORD = "pw-123456"
CSRF = "csrf-test-token"

SCHEMA = {
    "version": 1,
    "sections": [
        {"id": "part_a", "title": "第一部分"},
        {"id": "part_b", "title": "第二部分"},
    ],
    "questions": [
        {"id": "q1", "title": "第一题", "section": "part_a", "dimension": "焦虑"},
        {"id": "q2", "title": "第二题", "section": "part_b"},
        {"id": "q3", "title": "未分段题", "dimension": "抑郁"},
        {"id": "q4", "title": "未知分段题", "section": "missing"},
    ],
}


@pytest.fixture()
def world(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/stage6_bank.db")

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    _db.Base.metadata.create_all(engine)
    qs.ensure_indexes(bind=engine)
    monkeypatch.setattr(_db, "engine", engine)
    monkeypatch.setattr(qs, "engine", engine)
    monkeypatch.delenv("E4_URL", raising=False)
    app_utils._SESSION_USER_CACHE.clear()
    app_utils._RATE_BUCKETS.clear()

    with qs.Session(engine) as sess:
        sess.add(qs.Questionnaire(
            code="Q-STAGE6-DEMO",
            title="演示问卷",
            description="用于题库壳页核对的临时问卷",
            schema_json=json.dumps(SCHEMA, ensure_ascii=False),
            is_active=1,
        ))
        sess.commit()

    w = SimpleNamespace(
        admin_id=_db.create_user("s6-admin", PASSWORD, "admin"),
        advisor_id=_db.create_user("s6-adv", PASSWORD, "advisor", advisor_name="Mine"),
        viewer_id=_db.create_user("s6-view", PASSWORD, "viewer"),
    )
    yield w
    app_utils._SESSION_USER_CACHE.clear()
    app_utils._RATE_BUCKETS.clear()
    engine.dispose()


@pytest.fixture()
def app(world):
    import app as app_module
    application = app_module.create_app()
    application.config["TESTING"] = True
    application.secret_key = "test"
    return application


def _client(app, user_id, role, advisor_name=""):
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["role"] = role
        sess["advisor_name"] = advisor_name
        sess["_csrf_token"] = CSRF
    return client


def _toggle(client, qid, active):
    return client.post(
        f"/api/questionnaires/bank/{qid}/toggle",
        json={"active": active},
        headers={"X-CSRF-Token": CSRF},
    )


def test_page_source_contract():
    """页面只读自己那份源码：接口、角色门槛、分组与失败回滚顺序。"""
    text = PAGE.read_text(encoding="utf-8")

    for needle in (
        "/api/questionnaires/bank?with_schema=1",
        "/toggle",
        "问卷题目 · ",
        "收起题目",
        "其他题目",
        "旧版题库",
        'href="/questionnaires/bank"',
        "boot.policy.role",
        'role === "admin"',
        'role === "advisor"',
        "问卷题库仅对管理员与顾问开放",
    ):
        assert needle in text, f"缺少：{needle}"

    assert "dangerouslySetInnerHTML" not in text

    # 只读角色在发起任何题库请求之前就返回。
    assert text.index("if (!allowed) return;") < text.index("getJSON<BankResp>")

    # 刷新先清空展开行，避免保留过期预览。
    refresh_src = text[text.index("function refresh()"):text.index("function closePreview")]
    assert "setExpandedId(null)" in refresh_src

    # 启停：先确认 ok，再改状态；并挡住重复点击。
    toggle_src = text[text.index("async function toggleActive"):text.index("if (!allowed) {")]
    assert toggle_src.index("if (busyId !== null) return;") < toggle_src.index("setRows(")
    assert toggle_src.index("if (!body.ok) throw") < toggle_src.index("setRows(")


def test_bank_list_returns_schema_for_page_roles(app, world):
    for user_id, role in ((world.admin_id, "admin"), (world.advisor_id, "advisor")):
        resp = _client(app, user_id, role).get("/api/questionnaires/bank?with_schema=1")
        assert resp.status_code == 200
        data = resp.get_json()
        assert data["ok"] is True
        row = data["questionnaires"][0]
        assert row["title"] == "演示问卷"
        assert row["description"] == "用于题库壳页核对的临时问卷"
        assert row["code"] == "Q-STAGE6-DEMO"
        assert row["is_active"] == 1
        assert len(row["schema"]["questions"]) == 4
        assert [s["id"] for s in row["schema"]["sections"]] == ["part_a", "part_b"]


def test_bank_list_api_still_allows_viewer_but_page_denies_client_side(app, world):
    """接口授权保持原样；新页面的只读拒绝由页面角色门槛完成。"""
    resp = _client(app, world.viewer_id, "viewer").get("/api/questionnaires/bank?with_schema=1")
    assert resp.status_code == 200
    assert resp.get_json()["ok"] is True


def test_toggle_is_admin_only_and_confirms_server_state(app, world):
    advisor = _client(app, world.advisor_id, "advisor")
    viewer = _client(app, world.viewer_id, "viewer")
    admin = _client(app, world.admin_id, "admin")

    assert _toggle(advisor, 1, False).status_code == 403
    assert _toggle(viewer, 1, False).status_code == 403

    resp = _toggle(admin, 1, False)
    assert resp.status_code == 200
    assert resp.get_json() == {"ok": True, "is_active": 0}
    rows = admin.get("/api/questionnaires/bank?with_schema=1").get_json()["questionnaires"]
    assert rows[0]["is_active"] == 0

    resp = _toggle(admin, 1, True)
    assert resp.status_code == 200
    assert resp.get_json() == {"ok": True, "is_active": 1}


def test_toggle_missing_questionnaire_returns_404(app, world):
    resp = _toggle(_client(app, world.admin_id, "admin"), 9999, True)
    assert resp.status_code == 404
    assert resp.get_json()["ok"] is False


def test_old_bank_page_remains_admin_advisor_only(app, world):
    assert _client(app, world.admin_id, "admin").get("/questionnaires/bank").status_code == 200
    assert _client(app, world.advisor_id, "advisor").get("/questionnaires/bank").status_code == 200
    assert _client(app, world.viewer_id, "viewer").get("/questionnaires/bank").status_code == 403


# ---------------------------------------------------------------------------
# 识别规则版本接口（Flash 07）
# ---------------------------------------------------------------------------
GOOD_RULES = {"version": 1, "rules": [
    {"questionnaire_code": "Q-STAGE6-DEMO",
     "when": {"all": [{"code": "013", "op": "<", "value": 5}]},
     "reason": "焦虑偏低"}]}
BAD_RULES = {"version": 1, "rules": [
    {"questionnaire_code": "", "when": {"all": [{"code": "013", "op": "??", "value": 5}]}}]}


def _student_with_report():
    """建一个有 Y4 报告的临时学生，供试算接口读取 schema_124。"""
    student_id = _db.create_student("规则试算学生", advisor_name="Mine")
    _db.add_report(student_id, datetime.date.today(), "/tmp/bank-fixture.pdf",
                   json.dumps({"schema_124": [
                       {"code": "013", "label": "013 焦虑", "value": 3},
                       {"code": "130", "label": "130 其常模平均数", "value": 10}]},
                       ensure_ascii=False))
    return student_id


def _post(client, path, body):
    return client.post(path, json=body, headers={"X-CSRF-Token": CSRF})


def _save(client, rules, note=""):
    return _post(client, "/api/questionnaires/rules", {"rules": rules, "note": note})


def test_toggle_requires_explicit_boolean_and_never_silently_disables(app, world):
    """漏传 active 或传非布尔值时不得改状态：旧实现把畸形请求当成停用。"""
    admin = _client(app, world.admin_id, "admin")

    assert _post(admin, "/api/questionnaires/bank/1/toggle", {}).status_code == 400
    assert _post(admin, "/api/questionnaires/bank/1/toggle", {"active": None}).status_code == 400
    assert _post(admin, "/api/questionnaires/bank/1/toggle", {"active": "yes"}).status_code == 400
    assert _post(admin, "/api/questionnaires/bank/1/toggle", {"active": [0]}).status_code == 400
    rows = admin.get("/api/questionnaires/bank").get_json()["questionnaires"]
    assert rows[0]["is_active"] == 1


def test_toggle_accepts_zero_and_explicit_false_string(app, world):
    admin = _client(app, world.admin_id, "admin")

    assert _post(admin, "/api/questionnaires/bank/1/toggle",
                 {"active": "false"}).get_json() == {"ok": True, "is_active": 0}
    assert _post(admin, "/api/questionnaires/bank/1/toggle",
                 {"active": 1}).get_json() == {"ok": True, "is_active": 1}
    assert _post(admin, "/api/questionnaires/bank/1/toggle",
                 {"active": "0"}).get_json() == {"ok": True, "is_active": 0}


def test_rules_save_returns_validation_errors_but_keeps_the_draft(app, world):
    admin = _client(app, world.admin_id, "admin")

    saved = _save(admin, BAD_RULES, "坏的草稿")
    assert saved.status_code == 200
    body = saved.get_json()
    assert body["ok"] is True and body["errors"]
    versions = admin.get("/api/questionnaires/rules").get_json()["versions"]
    assert [v["status"] for v in versions] == ["draft"]


def test_invalid_draft_cannot_publish_and_leaves_the_active_version(app, world):
    admin = _client(app, world.admin_id, "admin")
    good_id = _save(admin, GOOD_RULES, "好版本").get_json()["version_id"]
    assert _post(admin, f"/api/questionnaires/rules/{good_id}/publish", {}).status_code == 200

    bad_id = _save(admin, BAD_RULES, "坏版本").get_json()["version_id"]
    blocked = _post(admin, f"/api/questionnaires/rules/{bad_id}/publish", {})
    assert blocked.status_code == 400
    assert blocked.get_json()["ok"] is False

    listing = admin.get("/api/questionnaires/rules").get_json()
    assert listing["published_id"] == good_id
    assert {v["id"]: v["status"] for v in listing["versions"]} == {
        good_id: "published", bad_id: "draft"}


def test_rules_trial_defaults_to_the_published_version(app, world):
    admin = _client(app, world.admin_id, "admin")
    vid = _save(admin, GOOD_RULES, "待发布").get_json()["version_id"]
    student_id = _student_with_report()

    # 未发布时没有任何默认规则可用 → 明确报错，而不是拿空规则试算。
    assert _post(admin, "/api/questionnaires/rules/try",
                 {"student_id": student_id}).status_code == 404

    assert _post(admin, f"/api/questionnaires/rules/{vid}/publish", {}).status_code == 200
    trial = _post(admin, "/api/questionnaires/rules/try", {"student_id": student_id})
    assert trial.status_code == 200
    body = trial.get_json()
    assert [h["questionnaire_code"] for h in body["hits"]] == ["Q-STAGE6-DEMO"]
    assert body["hits"][0]["reason"] == "焦虑偏低"
    assert body["hits"][0]["questionnaire_title"] == "演示问卷"
    assert body["report_id"] > 0

    # 显式传入的规则优先于已发布版本。
    no_hit = _post(admin, "/api/questionnaires/rules/try", {
        "student_id": student_id,
        "rules": {"version": 1, "rules": [{"questionnaire_code": "Q-STAGE6-DEMO",
                                           "when": {"all": [{"code": "013", "op": "<",
                                                             "value": 1}]}}]}})
    assert no_hit.get_json()["hits"] == []


def test_rules_trial_rejects_students_without_reports(app, world):
    admin = _client(app, world.admin_id, "admin")
    student_id = _db.create_student("无报告学生", advisor_name="Mine")
    resp = _post(admin, "/api/questionnaires/rules/try",
                 {"student_id": student_id, "rules": GOOD_RULES})
    assert resp.status_code == 404
    assert "暂无报告" in resp.get_json()["error"]


def test_rules_trial_respects_advisor_scope(app, world):
    advisor = _client(app, world.advisor_id, "advisor", "Mine")
    student_id = _student_with_report()
    assert _post(advisor, "/api/questionnaires/rules/try",
                 {"student_id": student_id, "rules": GOOD_RULES}).status_code == 200

    other = _db.create_student("别人名下的学生", advisor_name="Other")
    _db.add_report(other, datetime.date.today(), "/tmp/other.pdf",
                   json.dumps({"schema_124": [{"code": "013", "label": "013 焦虑",
                                               "value": 3}]}))
    assert _post(advisor, "/api/questionnaires/rules/try",
                 {"student_id": other, "rules": GOOD_RULES}).status_code == 403


def test_rules_delete_contract(app, world):
    admin = _client(app, world.admin_id, "admin")
    vid = _save(admin, GOOD_RULES).get_json()["version_id"]
    published = _save(admin, GOOD_RULES, "已发布").get_json()["version_id"]
    assert _post(admin, f"/api/questionnaires/rules/{published}/publish", {}).status_code == 200

    missing = _post(admin, "/api/questionnaires/rules/99999/delete", {})
    assert missing.status_code == 404
    assert missing.get_json()["error"] == "版本不存在"

    kept = _post(admin, f"/api/questionnaires/rules/{published}/delete", {})
    assert kept.status_code == 400
    assert admin.get(f"/api/questionnaires/rules/{published}").status_code == 200

    assert _post(admin, f"/api/questionnaires/rules/{vid}/delete", {}).status_code == 200
    assert admin.get(f"/api/questionnaires/rules/{vid}").status_code == 404


def test_rule_reads_allow_viewer_but_writes_are_admin_only(app, world):
    viewer = _client(app, world.viewer_id, "viewer")
    advisor = _client(app, world.advisor_id, "advisor")
    assert viewer.get("/api/questionnaires/rules").status_code == 200
    assert advisor.get("/api/questionnaires/rules").status_code == 200

    for client in (viewer, advisor):
        assert _save(client, GOOD_RULES).status_code == 403
        assert _post(client, "/api/questionnaires/rules/1/publish", {}).status_code == 403
        assert _post(client, "/api/questionnaires/rules/1/delete", {}).status_code == 403
