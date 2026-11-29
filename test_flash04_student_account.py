"""Flash 04 学生账号问卷：接口审计的运行时契约测试。

覆盖 inventory「Flash 04 Student account workflows」的 6 条规则 / 7 个方法绑定：
  GET  /student/home
  GET  /student/login
  POST /student/login
  POST /student/logout
  GET  /student/q/<aid>
  POST /student/q/<aid>/draft
  POST /student/q/<aid>/submit

运行在 tmp_path 独立 SQLite（复用 test_questionnaire_scoring 的 world/client），
不触碰 data/y4_students.db。
"""
import json
import re
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from werkzeug.security import generate_password_hash

import app_utils
import db as _db
import questionnaire_store as qs
from test_questionnaire_scoring import _answers, _schema, client, world  # noqa: F401

PASSWORD = "Fixture-Pass-9"
SEED_DIR = Path(__file__).resolve().parent / "questionnaires_seed"

MIXED_SCHEMA = {
    "version": 1,
    "sections": [
        {"id": "s1", "title": "第一部分 · 近况", "intro": "请回忆最近两周。"},
        {"id": "s2", "title": "第二部分 · 自评", "intro": ""},
    ],
    "questions": [
        {"id": "m1", "type": "single", "required": True, "title": "单选题", "section": "s1",
         "options": [{"value": "1", "label": "是"}, {"value": "2", "label": "否"}]},
        {"id": "m2", "type": "multi", "required": True, "title": "多选题", "section": "s1",
         "options": [{"value": "a", "label": "A"}, {"value": "b", "label": "B"}]},
        {"id": "m3", "type": "scale", "required": True, "title": "量表题", "section": "s2",
         "scale": {"min": 1, "max": 5, "min_label": "低", "max_label": "高"}},
        {"id": "m4", "type": "text", "required": False, "title": "补充题", "section": "s2",
         "max_length": 20},
    ],
}
MIXED_ANSWERS = {"m1": "1", "m2": ["a", "b"], "m3": "4", "m4": "无补充"}


@pytest.fixture(autouse=True)
def _clear_rate_limit():
    app_utils._RATE_BUCKETS.clear()
    yield
    app_utils._RATE_BUCKETS.clear()


@pytest.fixture()
def accounts(world):
    """两名学生各一个可登录账号，密码固定为 PASSWORD。"""
    with Session(world.engine) as sess:
        for sid, username in ((world.student_id, "Y4-9001"), (world.other_id, "Y4-9002")):
            sess.add(qs.StudentAccount(student_id=sid, username=username,
                                       password_hash=generate_password_hash(PASSWORD),
                                       is_active=1))
        sess.commit()
    return {"mine": "Y4-9001", "other": "Y4-9002"}


@pytest.fixture()
def mixed(world):
    """带分区、覆盖四种题型的问卷 id。"""
    with Session(world.engine) as sess:
        row = qs.Questionnaire(code="Q-MIX-01", title="混合题型问卷",
                               schema_json=json.dumps(MIXED_SCHEMA, ensure_ascii=False))
        sess.add(row)
        sess.commit()
        world.q["Q-MIX-01"] = (row.id, MIXED_SCHEMA)
        return row.id


def login(client, world, username="Y4-9001", student_id=None):
    """表单登录（真实契约：302 → /student/home）。"""
    res = client.post("/student/login", data={"username": username, "password": PASSWORD})
    assert res.status_code == 302, res.status_code
    with client.session_transaction() as sess:
        assert sess["student_id"] == (student_id or world.student_id)
    return res


def response_count(world, aid=None):
    with Session(world.engine) as sess:
        stmt = select(func.count()).select_from(qs.Response)
        if aid is not None:
            stmt = stmt.where(qs.Response.assignment_id == int(aid))
        return int(sess.execute(stmt).scalar() or 0)


# ---------------------------------------------------------------------------
# GET /student/home
# ---------------------------------------------------------------------------
def test_home_redirects_anonymous_with_next(client):
    res = client.get("/student/home")
    assert res.status_code == 302
    assert res.headers["Location"].endswith("/student/login?next=/student/home")


def test_home_lists_assigned_in_progress_and_submitted(client, world, accounts):
    done_id = world.submit("Q-ANX-01", 2)
    open_id = world.assign("Q-DEP-01")
    login(client, world)
    res = client.get("/student/home")
    html = res.get_data(as_text=True)
    assert res.status_code == 200
    assert "Q-DEP-01 问卷" in html and "Q-ANX-01 问卷" in html
    assert f'href="/student/q/{open_id}"' in html
    assert f'href="/student/q/{done_id}"' not in html
    assert "已提交 1 / 2 份" in html
    # 学生中心不展示计分结果
    assert "中度焦虑" not in html and "焦虑" not in html


def test_home_progress_comes_from_server_draft(client, world, accounts):
    aid = world.assign("Q-ANX-01")
    qs.save_draft(aid, {q["id"]: "1" for q in world.q["Q-ANX-01"][1]["questions"][:3]})
    login(client, world)
    html = client.get("/student/home").get_data(as_text=True)
    assert "已答 3 / 7" in html
    assert "继续作答" in html


def test_home_empty_state(client, world, accounts):
    login(client, world)
    html = client.get("/student/home").get_data(as_text=True)
    assert "目前没有待完成的问卷" in html
    assert "暂无待完成的问卷" in html


# ---------------------------------------------------------------------------
# GET /student/login
# ---------------------------------------------------------------------------
def test_login_page_contract(client):
    res = client.get("/student/login?error=测试错误&next=/student/q/3")
    html = res.get_data(as_text=True)
    assert res.status_code == 200
    assert 'name="username"' in html and 'name="password"' in html
    assert 'type="password"' in html
    assert "测试错误" in html
    assert 'name="next" value="/student/q/3"' in html
    assert "csrf" in html.lower()


def test_login_page_redirects_authenticated_student(client, world, accounts):
    login(client, world)
    res = client.get("/student/login")
    assert res.status_code == 302
    assert res.headers["Location"].endswith("/student/home")


# ---------------------------------------------------------------------------
# POST /student/login
# ---------------------------------------------------------------------------
def test_login_form_success_redirects_to_next(client, world, accounts):
    res = client.post("/student/login", data={"username": "Y4-9001", "password": PASSWORD,
                                              "next": "/student/q/7"})
    assert res.status_code == 302
    assert res.headers["Location"].endswith("/student/q/7")
    with client.session_transaction() as sess:
        assert sess["student_username"] == "Y4-9001"
        assert sess["student_name"] == "测试学生"


@pytest.mark.parametrize("username", ["y4-9001", "  Y4-9001  "])
def test_login_username_is_case_and_space_insensitive(client, world, accounts, username):
    res = client.post("/student/login", json={"username": username, "password": PASSWORD})
    assert res.status_code == 200 and res.get_json() == {"ok": True}


def test_login_json_success_and_failure_contracts(client, world, accounts):
    ok = client.post("/student/login", json={"username": "Y4-9001", "password": PASSWORD})
    assert (ok.status_code, ok.get_json()) == (200, {"ok": True})
    client.post("/student/logout")

    bad = client.post("/student/login", json={"username": "Y4-9001", "password": "wrong"})
    assert bad.status_code == 401
    assert bad.get_json()["ok"] is False and "账号或密码错误" in bad.get_json()["error"]

    missing = client.post("/student/login", json={})
    assert missing.status_code == 401


def test_login_form_failure_keeps_browser_state(client):
    res = client.post("/student/login", data={"username": "Y4-9001", "password": "wrong",
                                              "next": "/student/q/2"})
    html = res.get_data(as_text=True)
    # 观察到的契约：表单失败返回 200 + 错误文案（JSON 面返回 401）
    assert res.status_code == 200
    assert "账号或密码错误" in html
    assert 'name="next" value="/student/q/2"' in html
    # 观察到：路由把 username 传给了模板，但模板没有回填 → 失败后需重新输入账号
    assert 'value="Y4-9001"' not in html


def test_login_rejects_inactive_account(client, world, accounts):
    with Session(world.engine) as sess:
        acc = sess.execute(select(qs.StudentAccount)
                           .where(qs.StudentAccount.username == "Y4-9001")).scalars().first()
        acc.is_active = 0
        sess.commit()
    res = client.post("/student/login", json={"username": "Y4-9001", "password": PASSWORD})
    assert res.status_code == 401


def test_login_offsite_next_is_refused(client, world, accounts):
    for target in ("//evil.test/x", "/\\evil.test", "https://evil.test"):
        res = client.post("/student/login", data={"username": "Y4-9001", "password": PASSWORD,
                                                  "next": target})
        assert res.status_code == 302
        assert res.headers["Location"].endswith("/student/home")
        client.post("/student/logout")


def test_login_rate_limits_after_five_failures(client, world, accounts):
    for _ in range(5):
        assert client.post("/student/login",
                           json={"username": "Y4-9001", "password": "wrong"}).status_code == 401
    blocked = client.post("/student/login", json={"username": "Y4-9001", "password": PASSWORD})
    assert blocked.status_code == 429
    assert blocked.get_json()["ok"] is False
    # 表单面同一窗口同样 429
    assert client.post("/student/login",
                       data={"username": "Y4-9001", "password": PASSWORD}).status_code == 429


# ---------------------------------------------------------------------------
# POST /student/logout
# ---------------------------------------------------------------------------
def test_logout_clears_student_session(client, world, accounts):
    login(client, world)
    res = client.post("/student/logout")
    assert res.status_code == 302
    assert res.headers["Location"].endswith("/student/login")
    with client.session_transaction() as sess:
        assert "student_account_id" not in sess and "student_id" not in sess
    assert client.get("/student/home").status_code == 302


def test_logout_rejects_get(client):
    assert client.get("/student/logout").status_code == 405


def test_student_login_and_logout_leave_staff_session_intact(client, world, accounts):
    with client.session_transaction() as sess:
        sess["user_id"] = 1
        sess["role"] = "admin"
    login(client, world)
    with client.session_transaction() as sess:
        assert sess["user_id"] == 1 and sess["role"] == "admin"
    client.post("/student/logout")
    with client.session_transaction() as sess:
        assert sess["user_id"] == 1 and sess["role"] == "admin"
        assert "student_account_id" not in sess


# ---------------------------------------------------------------------------
# GET /student/q/<aid>
# ---------------------------------------------------------------------------
def test_form_requires_login(client, world):
    aid = world.assign("Q-ANX-01")
    res = client.get(f"/student/q/{aid}")
    assert res.status_code == 302
    assert res.headers["Location"].endswith(f"/student/login?next=/student/q/{aid}")


def test_form_renders_wizard_steps_for_sections_and_types(client, world, accounts, mixed):
    aid = world.assign("Q-MIX-01")
    qs.save_draft(aid, {"m1": "2"})
    login(client, world)
    res = client.get(f"/student/q/{aid}")
    html = res.get_data(as_text=True)
    assert res.status_code == 200
    wizard = json.loads(re.search(r"window\.Y4Q = (\{.*?\});</script>", html, re.S).group(1))
    assert [s["kind"] for s in wizard["steps"]] == [
        "intro", "q", "q", "intro", "q", "q", "check"]
    assert [s.get("n") for s in wizard["steps"] if s["kind"] == "q"] == [1, 2, 3, 4]
    assert wizard["mode"] == "account"
    assert wizard["formAction"] == f"/student/q/{aid}/submit"
    assert wizard["draftUrl"] == f"/student/q/{aid}/draft"
    assert wizard["draft"] == {"m1": "2"}
    assert wizard["steps"][0]["title"] == "第一部分 · 近况"
    assert wizard["steps"][2]["type"] == "multi"
    assert wizard["steps"][4]["type"] == "scale" and wizard["steps"][4]["scale"]["max"] == 5
    # 原生表单兜底路径同时存在，提交到同一 action
    assert f'action="/student/q/{aid}/submit"' in html
    assert 'id="q-fallback"' in html


def test_form_guards_ownership_status_and_missing(client, world, accounts):
    other_id = world.assign("Q-ANX-01", student_id=world.other_id)
    pending_id = world.assign("Q-DEP-01", status="pending")
    login(client, world)
    assert client.get(f"/student/q/{other_id}").status_code == 404
    assert client.get(f"/student/q/{pending_id}").status_code == 404
    assert client.get("/student/q/999999").status_code == 404

    submitted = world.submit("Q-ANX-01", 1)
    res = client.get(f"/student/q/{submitted}")
    assert res.status_code == 200
    assert "问卷已提交" in res.get_data(as_text=True)


# ---------------------------------------------------------------------------
# POST /student/q/<aid>/draft
# ---------------------------------------------------------------------------
def test_draft_saves_json_and_updates_home_progress(client, world, accounts):
    aid = world.assign("Q-ANX-01")
    login(client, world)
    answers = _answers(world.q["Q-ANX-01"][1], 2)
    res = client.post(f"/student/q/{aid}/draft", json={"answers": answers})
    assert (res.status_code, res.get_json()) == (200, {"ok": True})
    assert qs.get_draft(aid)["answers"] == answers
    assert "已答 7 / 7" in client.get("/student/home").get_data(as_text=True)


def test_draft_guards_ownership_pending_and_anonymous(client, world, accounts):
    other_id = world.assign("Q-ANX-01", student_id=world.other_id)
    login(client, world)
    assert client.post(f"/student/q/{other_id}/draft",
                       json={"answers": {}}).status_code == 404
    pending_id = world.assign("Q-DEP-01", status="pending")
    assert client.post(f"/student/q/{pending_id}/draft",
                       json={"answers": {}}).status_code == 404
    client.post("/student/logout")
    res = client.post(f"/student/q/{pending_id}/draft", json={"answers": {}})
    # 观察到：未登录的 JSON POST 走 302 跳登录（不是 401 JSON）
    assert res.status_code == 302


def test_draft_rejects_form_encoded_body_and_preserves_existing_draft(client, world, accounts):
    aid = world.assign("Q-ANX-01")
    qs.save_draft(aid, {"q1": "3"})
    login(client, world)
    res = client.post(f"/student/q/{aid}/draft", data={"q1": "3"})
    assert res.status_code == 400 and res.get_json()["ok"] is False
    assert qs.get_draft(aid)["answers"] == {"q1": "3"}


def test_draft_after_submission_does_not_restore_deleted_draft(client, world, accounts):
    aid = world.submit("Q-ANX-01", 1)
    login(client, world)
    res = client.post(f"/student/q/{aid}/draft", json={"answers": {"q1": "0"}})
    assert res.status_code == 400 and res.get_json()["ok"] is False
    assert qs.get_draft(aid)["answers"] == {}
    # 已提交任务只出现在「已完成」，不会回到待办入口
    html = client.get("/student/home").get_data(as_text=True)
    assert f'href="/student/q/{aid}"' not in html
    assert "已提交 1 / 1 份" in html


# ---------------------------------------------------------------------------
# POST /student/q/<aid>/submit
# ---------------------------------------------------------------------------
def test_submit_json_stores_response_and_remaining(client, world, accounts):
    aid = world.assign("Q-ANX-01")
    todo = world.assign("Q-DEP-01")
    login(client, world)
    answers = _answers(world.q["Q-ANX-01"][1], 2)
    res = client.post(f"/student/q/{aid}/submit", json={"answers": answers})
    assert (res.status_code, res.get_json()) == (200, {"ok": True, "remaining": 1})
    stored = qs.get_response(aid)
    assert stored["answers"] == answers and stored["submitted_via"] == "account"
    assert qs.get_assignment(aid)["status"] == "submitted"
    assert qs.get_draft(aid)["answers"] == {}
    assert qs.get_assignment(todo)["status"] == "sent"
    assert response_count(world, aid) == 1
    assert client.get("/student/home").status_code == 200
    # 提交后再次打开显示已提交，不再给作答入口
    assert "问卷已提交" in client.get(f"/student/q/{aid}").get_data(as_text=True)


def test_submit_native_form_redirects_home(client, world, accounts):
    aid = world.assign("Q-ANX-01")
    login(client, world)
    res = client.post(f"/student/q/{aid}/submit",
                      data=_answers(world.q["Q-ANX-01"][1], 1))
    assert res.status_code == 302
    assert res.headers["Location"].endswith("/student/home")
    assert qs.get_response(aid)["submitted_via"] == "account"


def test_submit_missing_required_json_and_form(client, world, accounts):
    aid = world.assign("Q-ANX-01")
    login(client, world)
    res = client.post(f"/student/q/{aid}/submit", json={"answers": {"q1": "1"}})
    assert res.status_code == 400
    body = res.get_json()
    assert body["ok"] is False and body["error"] == "答案校验未通过"
    assert body["errors"][0] == "第 2 题：需要作答"
    assert len(body["errors"]) == 6
    assert qs.get_assignment(aid)["status"] == "sent"
    assert response_count(world, aid) == 0

    form = client.post(f"/student/q/{aid}/submit", data={"q1": "1"})
    html = form.get_data(as_text=True)
    assert form.status_code == 400
    assert "第 2 题：需要作答" in html
    assert qs.get_assignment(aid)["status"] == "sent"


def test_submit_rejects_invalid_option_and_scale_range(client, world, accounts, mixed):
    aid = world.assign("Q-MIX-01")
    login(client, world)
    res = client.post(f"/student/q/{aid}/submit",
                      json={"answers": {"m1": "9", "m2": ["a", "zz"], "m3": "6"}})
    assert res.status_code == 400
    errors = res.get_json()["errors"]
    assert "第 1 题：选项 9 非法" in errors
    assert "第 2 题：选项 zz 非法" in errors
    assert "第 3 题：取值需在 1 到 5 之间" in errors

    ok = client.post(f"/student/q/{aid}/submit", json={"answers": MIXED_ANSWERS})
    assert ok.status_code == 200 and ok.get_json()["ok"] is True
    assert qs.get_response(aid)["answers"] == MIXED_ANSWERS
    assert qs.get_assignment(aid)["status"] == "submitted"


def test_submit_duplicate_is_rejected_without_second_response(client, world, accounts):
    aid = world.assign("Q-ANX-01")
    login(client, world)
    answers = _answers(world.q["Q-ANX-01"][1], 2)
    assert client.post(f"/student/q/{aid}/submit", json={"answers": answers}).status_code == 200
    again = client.post(f"/student/q/{aid}/submit", json={"answers": answers})
    assert again.status_code == 400
    assert again.get_json() == {"ok": False, "error": "该问卷已提交，请勿重复提交"}
    assert response_count(world, aid) == 1


def test_submit_guards_ownership_and_status(client, world, accounts):
    other_id = world.assign("Q-ANX-01", student_id=world.other_id)
    pending_id = world.assign("Q-DEP-01", status="pending")
    login(client, world)
    answers = _answers(world.q["Q-ANX-01"][1], 1)
    assert client.post(f"/student/q/{other_id}/submit",
                       json={"answers": answers}).status_code == 404
    assert client.post(f"/student/q/{pending_id}/submit",
                       json={"answers": answers}).status_code == 404
    assert response_count(world) == 0

    client.post("/student/logout")
    res = client.post(f"/student/q/{other_id}/submit", json={"answers": answers})
    assert res.status_code == 302


def test_session_expiry_returns_html_redirect_for_json_calls(client, world, accounts):
    """会话过期时草稿/提交的 JSON 调用拿到 302→登录页（不是 JSON 401）。

    前端 fetch 会跟随重定向拿到 200 HTML：草稿面据 r.ok 判为「已同步云端」，
    提交面则落入网络失败分支。此测试固定观察到的契约，供集成裁决。
    """
    aid = world.assign("Q-ANX-01")
    login(client, world)
    with client.session_transaction() as sess:
        sess.clear()
    draft = client.post(f"/student/q/{aid}/draft", json={"answers": {"q1": "1"}})
    assert draft.status_code == 302
    followed = client.post(f"/student/q/{aid}/draft", json={"answers": {"q1": "1"}},
                           follow_redirects=True)
    assert followed.status_code == 200 and "text/html" in followed.headers["Content-Type"]
    assert qs.get_draft(aid)["answers"] == {}
    submit = client.post(f"/student/q/{aid}/submit", json={"answers": {"q1": "1"}},
                         follow_redirects=True)
    assert submit.status_code == 200 and "text/html" in submit.headers["Content-Type"]
    assert qs.get_assignment(aid)["status"] == "sent"


# ---------------------------------------------------------------------------
# 真实题库 seed（来自主检出的 approved seeds）
# ---------------------------------------------------------------------------
def test_seed_questionnaire_renders_and_submits_through_account_flow(client, world, accounts):
    seed_path = SEED_DIR / "Q-ANX-01.json"
    if not seed_path.exists():
        pytest.skip("题库 seed 不在当前检出（从主检出复制 questionnaires_seed/ 后可跑）")
    seed = json.loads(seed_path.read_text(encoding="utf-8"))
    schema = seed["schema"]
    with Session(world.engine) as sess:
        row = sess.execute(select(qs.Questionnaire)
                           .where(qs.Questionnaire.code == "Q-ANX-01")).scalars().first()
        row.title = seed.get("title") or row.title
        row.schema_json = json.dumps(schema, ensure_ascii=False)
        sess.commit()
    aid = world.assign("Q-ANX-01")
    login(client, world)
    html = client.get(f"/student/q/{aid}").get_data(as_text=True)
    wizard = json.loads(re.search(r"window\.Y4Q = (\{.*?\});</script>", html, re.S).group(1))
    page_steps = [s for s in wizard["steps"] if s["kind"] == "q"]
    assert [s["id"] for s in page_steps] == [str(q["id"]) for q in schema["questions"]]
    assert [s["title"] for s in page_steps] == [q["title"] for q in schema["questions"]]
    # 原生表单兜底：每题都有同名输入，提交到同一 action
    assert 'id="q-fallback"' in html
    for q in schema["questions"]:
        assert f'name="{q["id"]}"' in html
    assert "csrf_token" in html

    answers = {}
    for q in schema["questions"]:
        qid = str(q["id"])
        if q["type"] == "multi":
            answers[qid] = [str(q["options"][0]["value"])]
        elif q["type"] == "scale":
            answers[qid] = str((q.get("scale") or {}).get("min", 1))
        elif q["type"] == "text":
            answers[qid] = "（无补充）"
        else:
            answers[qid] = str(q["options"][0]["value"])
    res = client.post(f"/student/q/{aid}/submit", json={"answers": answers})
    assert res.status_code == 200 and res.get_json()["ok"] is True
    assert qs.get_response(aid)["answers"] == answers
    assert qs.list_student_scores(world.student_id) is not None


# ---------------------------------------------------------------------------
# 附加观察：缓存头 / CSRF
# ---------------------------------------------------------------------------def test_student_pages_are_not_marked_no_store(client, world, accounts):
    """观察到：学生端页面没有 Cache-Control: no-store，登出后浏览器后退可复用缓存。"""
    login(client, world)
    for path in ("/student/home", "/student/q/" + str(world.assign("Q-ANX-01"))):
        res = client.get(path)
        assert res.status_code == 200
        assert "no-store" not in (res.headers.get("Cache-Control") or "")


def test_form_tokens_are_rendered_but_not_validated(client, world, accounts):
    """观察到：模板渲染 csrf_token，但服务端没有校验（全站一致的现状）。"""
    aid = world.assign("Q-ANX-01")
    login(client, world)
    html = client.get(f"/student/q/{aid}").get_data(as_text=True)
    assert 'name="csrf_token"' in html
    answers = _answers(world.q["Q-ANX-01"][1], 1)
    # 不带 csrf_token 的表单提交依然成功
    res = client.post(f"/student/q/{aid}/submit", data=answers)
    assert res.status_code == 302
    assert qs.get_assignment(aid)["status"] == "submitted"
