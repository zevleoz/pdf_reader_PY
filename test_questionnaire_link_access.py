# -*- coding: utf-8 -*-
"""Flash 05 · 一次性作答链接（``/q/<token>``）的契约测试。

覆盖 Flash 05 名单里的三个路由：作答页、云端草稿、提交（JSON 与原生表单降级）。
独立 SQLite，绝不触碰 ``data/y4_students.db``。
"""
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from flask import Flask
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session

import app_utils
import db as _db
import questionnaire_store as qs
from blueprints import questionnaires as qbp

SCHEMA = {
    "version": 1,
    "sections": [{"title": "第一部分", "intro": "请如实作答"}],
    "questions": [
        {"id": "q1", "type": "single", "required": True, "title": "单选题", "section": "第一部分",
         "dimension": "D", "options": [{"value": "0", "label": "甲"},
                                       {"value": "1", "label": "乙"}]},
        {"id": "q2", "type": "multi", "required": True, "title": "多选题", "section": "第一部分",
         "dimension": "D", "options": [{"value": "a", "label": "甲"}, {"value": "b", "label": "乙"}]},
        {"id": "q3", "type": "scale", "required": True, "title": "量表题", "section": "第一部分",
         "dimension": "D", "scale": {"min": 1, "max": 5}},
        {"id": "q4", "type": "text", "required": False, "title": "补充", "section": "第一部分",
         "dimension": "D", "max_length": 20},
    ],
}
ANSWERS = {"q1": "1", "q2": ["a", "b"], "q3": "4", "q4": "补充说明"}


@pytest.fixture
def env(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/link.db")

    @event.listens_for(engine, "connect")
    def _fk(dbapi_connection, _record):
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    _db.Base.metadata.create_all(engine)
    qs.ensure_indexes(bind=engine)
    monkeypatch.setattr(qs, "engine", engine)
    monkeypatch.setattr(_db, "engine", engine)

    with Session(engine) as sess:
        student = _db.Student(student_code="Y4-9501", name="链接学生")
        sess.add(student)
        sess.flush()
        sid = student.id
        q = qs.Questionnaire(code="Q-LINK-01", title="链接问卷",
                             schema_json=json.dumps(SCHEMA, ensure_ascii=False), is_active=1)
        sess.add(q)
        sess.commit()
        qid = q.id

    root = Path(__file__).resolve().parent
    app = Flask(__name__, template_folder=str(root / "templates"))
    app.secret_key = "test"
    monkeypatch.setattr(app_utils, "is_authenticated", lambda: True)
    app.register_blueprint(qbp.bp)
    app.jinja_env.filters["dt_short"] = app_utils.dt_short
    app.context_processor(lambda: {"csrf_token": lambda: "tok"})
    client = app.test_client()
    yield type("Env", (), {"client": client, "sid": sid, "qid": qid, "engine": engine})()
    engine.dispose()


def _assign(env, *, status="sent", delivery="link", token=True):
    aid, _ = qs.create_assignment(env.sid, env.qid, source="manual", status=status)
    with Session(env.engine) as sess:
        cur = sess.execute(qs.Assignment.__table__.update()
                           .where(qs.Assignment.id == aid).values(status=status, delivery=delivery))
        assert cur.rowcount == 1
        sess.commit()
    return aid, qs.issue_token(aid) if token else None


def _response_rows(env, aid):
    with Session(env.engine) as sess:
        return sess.execute(select(qs.Response)
                            .where(qs.Response.assignment_id == aid)).scalars().all()


def test_link_page_renders_form_with_token_actions(env):
    aid, raw = _assign(env)
    res = env.client.get(f"/q/{raw}")
    html = res.get_data(as_text=True)
    assert res.status_code == 200 and res.mimetype == "text/html"
    assert f'/q/{raw}/submit' in html and f'/q/{raw}/draft' in html
    assert '"mode": "link"' in html and f'"aid": {aid}' in html
    assert 'id="q-fallback"' in html          # 无 JS 降级整页表单同时在页面上


@pytest.mark.parametrize("token", ["", "nope"])
def test_unknown_link_is_404(env, token):
    assert env.client.get(f"/q/{token}").status_code == 404


def test_replacement_invalidates_the_previous_link(env):
    _, old = _assign(env)
    aid = qs.get_token_by_raw(old)["assignment_id"]
    new = qs.issue_token(aid)
    assert env.client.get(f"/q/{old}").status_code == 404
    assert env.client.get(f"/q/{new}").status_code == 200


def test_draft_round_trip_is_served_back(env):
    aid, raw = _assign(env)
    res = env.client.post(f"/q/{raw}/draft", json={"answers": {"q1": "1", "q4": "写了一半"}})
    assert res.get_json() == {"ok": True}
    assert qs.get_draft(aid)["answers"]["q4"] == "写了一半"
    html = env.client.get(f"/q/{raw}").get_data(as_text=True)
    assert "写了一半" in html and '"serverAt"' in html


def test_submit_binds_response_to_student_and_consumes_token(env):
    aid, raw = _assign(env)
    res = env.client.post(f"/q/{raw}/submit", json={"answers": ANSWERS})
    assert res.get_json() == {"ok": True}
    rows = _response_rows(env, aid)
    assert len(rows) == 1
    assert rows[0].student_id == env.sid
    assert rows[0].submitted_via == "link"
    assert json.loads(rows[0].answers_json) == ANSWERS
    assert qs.get_assignment(aid)["status"] == "submitted"
    assert qs.get_token_by_raw(raw)["used_at"]
    assert qs.get_draft(aid)["answers"] == {}


def test_second_submit_is_refused_and_keeps_one_response(env):
    aid, raw = _assign(env)
    assert env.client.post(f"/q/{raw}/submit", json={"answers": ANSWERS}).status_code == 200
    again = env.client.post(f"/q/{raw}/submit", json={"answers": ANSWERS})
    assert again.status_code == 400 and again.get_json()["ok"] is False
    assert "已完成作答" in again.get_json()["error"]
    assert len(_response_rows(env, aid)) == 1
    used = env.client.get(f"/q/{raw}")
    assert used.status_code == 200 and "问卷已提交" in used.get_data(as_text=True)


def test_native_form_submit_marks_link_delivery(env):
    aid, raw = _assign(env)
    res = env.client.post(f"/q/{raw}/submit", data={"q1": "1", "q2": ["a", "b"], "q3": "4"})
    assert res.status_code == 200 and "提交成功" in res.get_data(as_text=True)
    rows = _response_rows(env, aid)
    assert len(rows) == 1 and rows[0].submitted_via == "link"


def test_validation_error_cites_question_numbers_and_writes_nothing(env):
    aid, raw = _assign(env)
    res = env.client.post(f"/q/{raw}/submit", json={"answers": {"q1": "1"}})
    body = res.get_json()
    assert res.status_code == 400 and body["ok"] is False
    assert any("第 2 题" in e for e in body["errors"])
    assert not _response_rows(env, aid) and qs.get_token_by_raw(raw)["used_at"] is None


def test_expired_link_blocks_page_draft_and_submit(env):
    aid, raw = _assign(env)
    with Session(env.engine) as sess:
        sess.execute(qs.AssignmentToken.__table__.update()
                     .where(qs.AssignmentToken.token == qs._hash_token(raw))
                     .values(expires_at=datetime.utcnow() - timedelta(minutes=1)))
        sess.commit()
    assert "链接已过期" in env.client.get(f"/q/{raw}").get_data(as_text=True)
    assert env.client.post(f"/q/{raw}/draft", json={"answers": {"q1": "1"}}).status_code == 400
    assert env.client.post(f"/q/{raw}/submit", json={"answers": ANSWERS}).status_code == 400
    assert not _response_rows(env, aid)


def test_submitted_assignment_link_reports_done(env):
    aid, raw = _assign(env, delivery="both")
    qs.submit_response(aid, ANSWERS, "account")
    page = env.client.get(f"/q/{raw}")
    assert page.status_code == 200 and "问卷已提交" in page.get_data(as_text=True)
    res = env.client.post(f"/q/{raw}/submit", json={"answers": ANSWERS})
    assert res.status_code == 400 and len(_response_rows(env, aid)) == 1


def test_non_json_draft_post_must_not_wipe_saved_draft(env):
    aid, raw = _assign(env)
    env.client.post(f"/q/{raw}/draft", json={"answers": {"q4": "已保存"}})
    response = env.client.post(f"/q/{raw}/draft", data={"q4": "表单提交"})
    assert response.status_code == 400 and response.get_json()["ok"] is False
    assert qs.get_draft(aid)["answers"] == {"q4": "已保存"}


def test_link_draft_in_flight_cannot_recreate_draft_after_submit(env, monkeypatch):
    aid, raw = _assign(env)
    assert qs.save_draft(aid, {"q4": "已保存"})
    save_draft = qs.save_draft

    def save_after_submit(assignment_id, answers):
        assert qs.submit_response(aid, ANSWERS, "link")["ok"]
        return save_draft(assignment_id, answers)

    monkeypatch.setattr(qs, "save_draft", save_after_submit)
    response = env.client.post(f"/q/{raw}/draft", json={"answers": {"q4": "迟到的草稿"}})
    assert response.status_code == 400
    assert qs.get_draft(aid)["answers"] == {}
    assert qs.get_response(aid)["answers"] == ANSWERS
