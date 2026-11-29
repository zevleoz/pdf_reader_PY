# -*- coding: utf-8 -*-
"""Flash 06：问卷任务创建接口的入参校验。

``POST /api/questionnaires/assignments`` 原先只把 ``student_id`` 转 int，
``questionnaire_id`` 传非数字时在 ``qs.get_questionnaire`` 的 ``int(qid)`` 处抛
ValueError，浏览器拿到 500 而不是可读的 400。
"""
from __future__ import annotations

import pytest
from flask import Flask

import app_utils
import db as _db
import questionnaire_store as qs


@pytest.fixture()
def client(tmp_path, monkeypatch):
    from sqlalchemy import create_engine, event

    engine = create_engine(f"sqlite:///{tmp_path}/flash06.db")

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    _db.Base.metadata.create_all(engine)
    qs.ensure_indexes(bind=engine)
    monkeypatch.setattr(qs, "engine", engine)
    monkeypatch.setattr(_db, "engine", engine)
    monkeypatch.setattr(app_utils, "is_authenticated", lambda: True)

    student_id = _db.create_student("校验学生", advisor_name="Mine")
    with _db.Session(engine) as sess:
        q = qs.Questionnaire(code="Q-CHECK-01", title="校验问卷",
                             schema_json='{"questions": [{"id": "q1", "type": "single"}]}',
                             is_active=1)
        sess.add(q)
        sess.commit()
        qid = q.id

    app = Flask(__name__)
    app.secret_key = "test-secret"
    from blueprints import questionnaires as qb

    app.register_blueprint(qb.bp)

    c = app.test_client()
    with c.session_transaction() as sess:
        sess["user_id"] = 1
        sess["role"] = "admin"
    c.student_id = student_id
    c.questionnaire_id = qid
    yield c
    engine.dispose()


def test_non_numeric_questionnaire_id_is_400(client):
    res = client.post("/api/questionnaires/assignments",
                      json={"student_id": client.student_id, "questionnaire_id": "abc"})

    assert res.status_code == 400
    assert res.get_json() == {"ok": False, "error": "questionnaire_id 必须是数字"}


def test_numeric_string_questionnaire_id_still_creates(client):
    res = client.post("/api/questionnaires/assignments",
                      json={"student_id": client.student_id,
                            "questionnaire_id": str(client.questionnaire_id)})

    assert res.status_code == 200
    body = res.get_json()
    assert body["ok"] is True and body["created"] is True
    assert qs.get_assignment(body["assignment_id"])["questionnaire_id"] == client.questionnaire_id


def test_unknown_code_is_400(client):
    res = client.post("/api/questionnaires/assignments",
                      json={"student_id": client.student_id, "code": "Q-NOPE"})

    assert res.status_code == 400
