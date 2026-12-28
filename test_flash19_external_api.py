"""Flash 19 · 外部 API 与合作方接口审计的聚焦检查。

覆盖基线未覆盖的契约面：/api/v1 的 OPTIONS/CORS/表示形式/限流、未知路径语义、
文档端点数量、E4 协议缓存边界，以及合作方 API 的 HTTPS/权限/幂等/放行/撤回/
回调投递与办公室容量共用。全部使用临时 SQLite 与虚构数据。
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session

import app_utils
import db
import growth_talk_store as gt_store
import partner_reservations
import y4_upload

V1_KEY = "test-global-key-0123456789abcdef"
TOKENS = {
    ("alpha", "booking"): "A" * 43,
    ("alpha", "results"): "B" * 43,
    ("beta", "booking"): "C" * 43,
    ("beta", "results"): "D" * 43,
    ("gamma", "results"): "E" * 43,
    ("delta", "booking"): "H" * 43,
    ("delta", "results"): "I" * 43,
}
HTTPS = "https://institute.example"
PREFIX = "/api/partners/v1/y4"
INTERNAL = "/api/internal/partners/v1/y4"
F19_RULES = {
    "/api/internal/partners/v1/y4/reservations/<reservation_id>/releases": {"OPTIONS", "POST"},
    "/api/internal/partners/v1/y4/reservations/<reservation_id>/releases/<version>": {"DELETE", "OPTIONS"},
    "/api/partners/v1/y4/availability": {"GET", "HEAD", "OPTIONS"},
    "/api/partners/v1/y4/reservations": {"OPTIONS", "POST"},
    "/api/partners/v1/y4/reservations/<reservation_id>": {"GET", "HEAD", "OPTIONS"},
    "/api/partners/v1/y4/reservations/<reservation_id>/results/<version>": {"GET", "HEAD", "OPTIONS"},
    "/api/v1/<path:_any>": {"OPTIONS"},
    "/api/v1/growth-talk-reports/<int:report_id>": {"GET", "HEAD", "OPTIONS"},
    "/api/v1/health": {"GET", "HEAD", "OPTIONS"},
    "/api/v1/reports/<int:report_id>": {"GET", "HEAD", "OPTIONS"},
    "/api/v1/reports/<int:report_id>/e4-protocol": {"GET", "HEAD", "OPTIONS"},
    "/api/v1/reports/<int:report_id>/pdf": {"GET", "HEAD", "OPTIONS"},
    "/api/v1/reports/<int:report_id>/y4-json": {"GET", "HEAD", "OPTIONS"},
    "/api/v1/reports/<int:report_id>/y4-md": {"GET", "HEAD", "OPTIONS"},
    "/api/v1/students": {"GET", "HEAD", "OPTIONS"},
    "/api/v1/students/<int:student_id>/growth-talk-reports": {"GET", "HEAD", "OPTIONS"},
    "/api/v1/students/<int:student_id>/reports": {"GET", "HEAD", "OPTIONS"},
}


def _cred(token, scope):
    return {"sha256": hashlib.sha256(token.encode()).hexdigest(), "scopes": [scope]}


def _partner(partner_id, scopes, callback=True):
    row = {"id": partner_id, "enabled": True, "scopes": scopes,
           "credentials": [_cred(TOKENS[(partner_id, s)], s) for s in scopes]}
    if callback:
        row["callback_url"] = f"https://{partner_id}.example/y4"
        row["webhook_secret"] = ("synthetic-secret-" + partner_id + "-fixture")[:64].ljust(32, "x")
    return row


@pytest.fixture()
def world(tmp_path, monkeypatch):
    """隔离 SQLite + 三位虚构合作方 + 应用实例。"""
    engine = create_engine(f"sqlite:///{tmp_path}/flash19.db")

    @event.listens_for(engine, "connect")
    def _fk(conn, _rec):
        conn.execute("PRAGMA foreign_keys=ON")

    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "DATABASE_URL", f"sqlite:///{tmp_path}/flash19.db")
    import questionnaire_store
    monkeypatch.setattr(questionnaire_store, "engine", engine)
    monkeypatch.delenv("Y4_PARTNERS_FILE", raising=False)
    monkeypatch.setenv("Y4_PARTNERS_JSON", json.dumps([
        _partner("alpha", ["booking", "results"]),
        _partner("beta", ["booking", "results"]),
        _partner("gamma", ["results"]),
        _partner("delta", ["booking", "results"], callback=False),
    ]))
    app_utils._SESSION_USER_CACHE.clear()
    app_utils._RATE_BUCKETS.clear()
    from app import create_app
    application = create_app()
    application.config.update(TESTING=True, SECRET_KEY="flash19-audit")
    yield application, engine, tmp_path
    app_utils._SESSION_USER_CACHE.clear()
    app_utils._RATE_BUCKETS.clear()
    engine.dispose()


def _v1_client(application, monkeypatch, key=V1_KEY):
    from blueprints import api_v1
    monkeypatch.setattr(api_v1, "Y4_API_KEY", key)
    return application.test_client(), api_v1


def _auth_key(token=TOKENS[("alpha", "booking")]):
    return {"Authorization": "Bearer " + token}


def _seed_v1_fixtures(tmp_path):
    student = db.create_student("虚构接口学生", grade="G11", school="虚构中学")
    pdf = tmp_path / "report.pdf"
    pdf.write_bytes(b"%PDF-1.4 synthetic")
    raw = {"student": {"name": "虚构接口学生", "test_date": "2026-11-20"},
           "schema_124": [{"code": "068", "label": "学习动机-自我效能感", "type": "number", "value": "72"}]}
    report = db.add_report(student, date(2026, 11, 20), str(pdf), json.dumps(raw))
    db.save_interpretation(report, "虚构解读")
    source = gt_store.create_source(student, "GROWTH_TALK", "GROWTH_TALK", "虚构纪要", "正文")
    run = gt_store.create_run(student, source["id"])
    confirmed = gt_store.create_report(student, run["id"], json.dumps({"schema": "fixture"}), "顾问A")
    draft_run = gt_store.create_run(student, source["id"])
    with Session(db.engine) as sess:
        sess.add(gt_store.GtReport(student_id=student, run_id=draft_run["id"], version=2,
                                   status="DRAFT", payload="{}", confirmed_by="草稿"))
        sess.commit()
    return {"student": student, "report": report, "pdf": pdf, "gt": confirmed["id"]}


def _admin(application, role="admin"):
    user_id = db.create_user(f"flash19-{role}", "fixture-pass", role)
    client = application.test_client()
    with client.session_transaction(base_url=HTTPS) as state:
        state.update(user_id=user_id, role=role, _csrf_token="audit-csrf")
    return client, {"X-CSRF-Token": "audit-csrf"}, user_id


def _ready_round(student_id, report_id, pdf_path, *, minutes=True):
    if minutes:
        db.add_minutes(student_id, report_id, "虚构原始纪要", "虚构解读会纪要")
    state = y4_upload._blank_state()
    state["slots"]["A2"].update(state="done", has_data=True, read_at="2026-01-01T09:00:00Z")
    state["build"].update(state="done", v2_path=str(pdf_path), student_name="虚构合作学生",
                          built_at="2026-01-01T10:00:00Z")
    return y4_upload.create_round(student_id, "flash19", report_id, state)


def _reserve(client, token, payload):
    return client.post(PREFIX + "/reservations", base_url=HTTPS, json=payload,
                       headers={"Authorization": "Bearer " + token})


def _tomorrow():
    return datetime.now(ZoneInfo("Asia/Shanghai")).date() + timedelta(days=1)


def _payload(**changes):
    body = {"external_reservation_id": "ext-1", "external_student_id": "stu-1",
            "student_name": "虚构合作学生", "location_id": db.get_default_location_id(),
            "appointment_time": f"{_tomorrow().isoformat()}T10:00:00+08:00"}
    body.update(changes)
    return body


def test_route_map_matches_inventory_and_methods(world):
    application, _, _ = world
    found = {str(rule): set(rule.methods) for rule in application.url_map.iter_rules()
             if str(rule).startswith(("/api/v1/", "/api/partners/v1/", "/api/internal/partners/v1/"))}
    assert found == F19_RULES
    rules = list(application.url_map.iter_rules())
    institute = [(rule.rule, sorted(rule.methods - {"OPTIONS", "HEAD"}))
                 for rule in rules if rule.rule.startswith("/api/institute/")]
    assert sorted(institute) == [
        ("/api/institute/activity", ["GET"]),
        ("/api/institute/calendar", ["GET"]),
        ("/api/institute/calendar", ["PUT"]),
        ("/api/institute/learning", ["POST"]),
        ("/api/institute/oral/approve/<int:uid>", ["POST"]),
        ("/api/institute/oral/paper", ["POST"]),
        ("/api/institute/oral/progress", ["PUT"]),
        ("/api/institute/oral/reviews", ["GET"]),
        ("/api/institute/oral/reviews/<int:aid>", ["GET"]),
        ("/api/institute/oral/reviews/<int:aid>/<action>", ["POST"]),
        ("/api/institute/oral/reviews/<int:aid>/audio", ["GET"]),
        ("/api/institute/oral/submit/<int:pid>/<code>", ["POST"]),
        ("/api/institute/team", ["GET"]),
        ("/api/institute/team/<int:booking_id>", ["GET"]),
        ("/api/institute/team/<int:booking_id>", ["POST"]),
        ("/api/institute/training/y4", ["GET"]),
        ("/api/institute/training/y4/tablet-pin", ["POST"]),
    ]
    feishu = [(rule.rule, sorted(rule.methods - {"OPTIONS", "HEAD"}))
               for rule in rules if rule.rule.startswith("/auth/feishu")]
    assert sorted(feishu) == [
        ("/auth/feishu", ["GET", "POST"]), ("/auth/feishu/callback", ["GET"]),
        ("/auth/feishu/confirm", ["GET", "POST"]),
    ]
    assert len(rules) == 340 + len(institute) + len(feishu)


def test_v1_health_auth_and_error_envelope(world, monkeypatch):
    application, _, tmp_path = world
    client, api_v1 = _v1_client(application, monkeypatch)
    body = client.get("/api/v1/health").get_json()
    assert body["service"] == "y4-api" and body["version"] == "v1" and body["status"] == "healthy"
    assert body["time"].endswith("+00:00")
    assert client.get("/api/v1/students").status_code == 401
    assert client.get("/api/v1/students", headers={"Authorization": "Bearer nope"}).status_code == 401
    monkeypatch.setattr(api_v1, "Y4_API_KEY", "")
    reply = client.get("/api/v1/students", headers={"Authorization": "Bearer " + V1_KEY})
    assert reply.status_code == 503 and reply.get_json()["code"] == "SERVICE_UNAVAILABLE"


def test_v1_read_representations(world, monkeypatch):
    application, _, tmp_path = world
    client, api_v1 = _v1_client(application, monkeypatch)
    monkeypatch.setattr(api_v1, "BASE_DIR", tmp_path)
    fx = _seed_v1_fixtures(tmp_path)
    headers = {"Authorization": "Bearer " + V1_KEY}

    students = client.get("/api/v1/students", headers=headers).get_json()
    assert set(students["students"][0]) == {"id", "name", "grade", "school",
                                            "report_count", "latest_report_date"}
    reports = client.get(f"/api/v1/students/{fx['student']}/reports", headers=headers).get_json()
    assert reports["reports"][0]["has_interpretation"] is True
    assert client.get("/api/v1/students/999999/reports", headers=headers).get_json()["reports"] == []
    assert client.get("/api/v1/students/0/reports", headers=headers).get_json()["code"] == "BAD_REQUEST"

    listed = client.get(f"/api/v1/students/{fx['student']}/growth-talk-reports", headers=headers).get_json()
    assert [row["id"] for row in listed["reports"]] == [fx["gt"]]
    assert client.get(f"/api/v1/growth-talk-reports/{fx['gt']}", headers=headers).get_json()["report"] == {
        "schema": "fixture"}

    meta = client.get(f"/api/v1/reports/{fx['report']}", headers=headers).get_json()["report"]
    assert set(meta) == {"report_id", "student_id", "student_name", "grade", "report_date",
                         "has_interpretation"}
    y4 = client.get(f"/api/v1/reports/{fx['report']}/y4-json", headers=headers).get_json()["json"]
    assert set(y4) == {"meta", "dimensions", "norm_references", "ai_interpretation"}
    assert y4["meta"]["student"] == "虚构接口学生" and "student_name" not in y4["meta"]

    md = client.get(f"/api/v1/reports/{fx['report']}/y4-md", headers=headers)
    assert md.status_code == 200 and md.mimetype == "text/markdown"
    assert "attachment" in md.headers["Content-Disposition"]
    assert client.get(f"/api/v1/reports/{fx['report']}/y4-md?include_raw=bogus",
                      headers=headers).get_json()["code"] == "BAD_REQUEST"
    pdf = client.get(f"/api/v1/reports/{fx['report']}/pdf", headers=headers)
    assert pdf.status_code == 200 and pdf.mimetype == "application/pdf"
    assert client.get("/api/v1/reports/999999/pdf", headers=headers).get_json()["code"] == "NOT_FOUND"


def test_v1_pdf_path_fence_rejects_files_outside_project(world, monkeypatch):
    application, _, tmp_path = world
    client, api_v1 = _v1_client(application, monkeypatch)
    fx = _seed_v1_fixtures(tmp_path)
    monkeypatch.setattr(api_v1, "BASE_DIR", tmp_path / "other-root")
    reply = client.get(f"/api/v1/reports/{fx['report']}/pdf",
                       headers={"Authorization": "Bearer " + V1_KEY})
    assert reply.status_code == 404 and reply.get_json()["code"] == "NOT_FOUND"


def test_v1_options_and_cors_headers(world, monkeypatch):
    application, _, _ = world
    client, _ = _v1_client(application, monkeypatch)
    known = client.options("/api/v1/students")
    assert known.status_code == 200 and {"GET", "OPTIONS"} <= set(known.headers["Allow"].split(", "))
    assert known.headers["Access-Control-Allow-Origin"] == "*"
    assert "Authorization" in known.headers["Access-Control-Allow-Headers"]
    unknown = client.options("/api/v1/anything")
    assert unknown.status_code == 204
    assert unknown.headers["Access-Control-Allow-Origin"] == "*"
    assert client.head("/api/v1/health").status_code == 200
    day = _tomorrow().isoformat()
    partner = client.get(PREFIX + f"/availability?location_id={db.get_default_location_id()}&date={day}",
                         base_url=HTTPS, headers=_auth_key())
    assert partner.headers.get("Access-Control-Allow-Origin") is None
    assert partner.headers["Cache-Control"] == "no-store"


def test_v1_rate_limit_is_60_per_minute_per_address(world, monkeypatch):
    application, _, _ = world
    client, _ = _v1_client(application, monkeypatch)
    app_utils._RATE_BUCKETS.clear()
    headers = {"Authorization": "Bearer " + V1_KEY}
    fixed = {"REMOTE_ADDR": "10.6.6.6"}
    codes = [client.get("/api/v1/students", headers=headers, environ_overrides=fixed).status_code
             for _ in range(61)]
    assert codes[:60] == [200] * 60
    assert codes[60] == 429
    other = client.get("/api/v1/students", headers=headers,
                       environ_overrides={"REMOTE_ADDR": "10.6.6.7"})
    assert other.status_code == 200


def test_e4_protocol_cache_hits_and_interpretation_invalidates(world, monkeypatch):
    application, _, tmp_path = world
    client, api_v1 = _v1_client(application, monkeypatch)
    fx = _seed_v1_fixtures(tmp_path)
    monkeypatch.setattr(api_v1, "BASE_DIR", tmp_path)
    calls = {"n": 0}

    def fake_core(*_a, **_kw):
        calls["n"] += 1
        return {"ok": True, "content_md": f"# 协议 {calls['n']}",
                "stats": {"step2": [{"model": "m"}], "step3": {"model": "m"}}}

    monkeypatch.setattr(api_v1, "_generate_e4_protocol_core", fake_core)
    api_v1._E4_CACHE.clear()
    headers = {"Authorization": "Bearer " + V1_KEY}
    first = client.get(f"/api/v1/reports/{fx['report']}/e4-protocol", headers=headers)
    second = client.get(f"/api/v1/reports/{fx['report']}/e4-protocol", headers=headers)
    assert (first.headers["X-Cache"], second.headers["X-Cache"]) == ("MISS", "HIT")
    assert calls["n"] == 1
    db.save_interpretation(fx["report"], "虚构解读 v2")
    third = client.get(f"/api/v1/reports/{fx['report']}/e4-protocol", headers=headers)
    assert third.headers["X-Cache"] == "MISS" and calls["n"] == 2


def test_partner_transport_scope_and_identity(world):
    application, _, _ = world
    client = application.test_client()
    day = _tomorrow().isoformat()
    location = db.get_default_location_id()
    plain = client.get(PREFIX + f"/availability?location_id={location}&date={day}",
                       base_url="http://institute.example", headers=_auth_key())
    assert plain.status_code == 400 and plain.get_json() == {"error": "https_required"}
    proxied = client.get(PREFIX + f"/availability?location_id={location}&date={day}",
                         base_url="http://institute.example", headers={
                             **_auth_key(), "X-Forwarded-Proto": "https"})
    assert proxied.status_code == 200
    anonymous = client.get(PREFIX + f"/availability?location_id={location}&date={day}", base_url=HTTPS)
    assert anonymous.status_code == 401
    assert anonymous.headers["WWW-Authenticate"] == 'Bearer realm="y4-partners"'
    results_only = client.get(PREFIX + f"/availability?location_id={location}&date={day}",
                              base_url=HTTPS, headers=_auth_key(TOKENS[("alpha", "results")]))
    assert results_only.status_code == 403
    assert results_only.get_json() == {"error": "partner_scope_required"}


def test_partner_reservation_replay_conflict_window_and_validation(world):
    application, _, _ = world
    client = application.test_client()
    book = _auth_key()
    first = _reserve(client, TOKENS[("alpha", "booking")], _payload())
    assert first.status_code == 201
    assert set(first.get_json()) == {"id", "external_reservation_id", "location_id",
                                     "appointment_time", "confirmed_at", "status"}
    utc_replay = _reserve(client, TOKENS[("alpha", "booking")], _payload(
        appointment_time=f"{_tomorrow().isoformat()}T02:00:00Z"))
    assert utc_replay.status_code == 200 and utc_replay.get_json() == first.get_json()
    conflict = _reserve(client, TOKENS[("alpha", "booking")], _payload(student_name="改名"))
    assert conflict.status_code == 409 and conflict.get_json() == {"error": "reservation_conflict"}
    assert _reserve(client, TOKENS[("beta", "booking")], _payload()).status_code == 201
    assert client.get(PREFIX + f"/reservations/{first.get_json()['id']}", base_url=HTTPS,
                      headers=_auth_key(TOKENS[("beta", "booking")])).status_code == 404

    far = (datetime.now(ZoneInfo("Asia/Shanghai")) + timedelta(days=29)).date()
    assert client.get(PREFIX + f"/availability?location_id=1&date={far.isoformat()}",
                      base_url=HTTPS, headers=book).status_code == 200
    beyond = (datetime.now(ZoneInfo("Asia/Shanghai")) + timedelta(days=30)).date()
    assert client.get(PREFIX + f"/availability?location_id=1&date={beyond.isoformat()}",
                      base_url=HTTPS, headers=book).status_code == 400
    for change in ({"appointment_time": "2026-01-01T10:00:00"},
                   {"appointment_time": f"{_tomorrow().isoformat()}T10:07:00+08:00"},
                   {"location_id": True}, {"extra": 1}):
        reply = _reserve(client, TOKENS[("alpha", "booking")], _payload(**change))
        assert reply.status_code == 400 and reply.get_json() == {"error": "invalid_request"}


def test_partner_release_flow_admin_csrf_readiness_and_withdrawal(world):
    application, engine, tmp_path = world
    client = application.test_client()
    staff, csrf, _ = _admin(application)
    advisor, _, _ = _admin(application, role="advisor")

    created = _reserve(client, TOKENS[("alpha", "booking")], _payload()).get_json()
    reservation_id = created["id"]
    record = partner_reservations.get_reservation("alpha", reservation_id)
    student_id = record["student_id"]
    pdf = tmp_path / "partner.pdf"
    pdf.write_bytes(b"%PDF-1.4 synthetic")
    raw = {"student": {"name": "虚构合作学生", "test_date": _tomorrow().isoformat()},
           "schema_124": [{"code": "068", "label": "学习动机", "value": "72", "unit": "分"}]}
    report_id = db.add_report(student_id, _tomorrow(), str(pdf), json.dumps(raw))
    db.save_interpretation(report_id, "虚构合作解读")
    round_id = _ready_round(student_id, report_id, pdf, minutes=False)

    url = f"{INTERNAL}/reservations/{reservation_id}/releases"
    approval = {"partner_id": "alpha", "round_id": round_id, "report_id": report_id,
                "approval_reference": "REF-1", "fields": {"068": ["value", "unit"]},
                "include_assessment_date": True}
    assert client.post(url, base_url=HTTPS, json=approval).status_code == 401
    assert advisor.post(url, base_url=HTTPS, json=approval, headers=csrf).status_code == 403
    assert staff.post(url, base_url=HTTPS, json=approval).status_code == 403
    unready = staff.post(url, base_url=HTTPS, json=approval, headers=csrf)
    assert unready.status_code == 409 and unready.get_json()["code"] == "RESULT_NOT_READY"

    db.add_minutes(student_id, report_id, "虚构原始纪要", "虚构解读会纪要")
    published = staff.post(url, base_url=HTTPS, json=approval, headers=csrf)
    assert published.status_code == 201, published.get_json()
    version = published.get_json()["version"]
    replay = staff.post(url, base_url=HTTPS, json=approval, headers=csrf)
    assert replay.status_code == 200 and replay.get_json()["version"] == version
    assert staff.post(url, base_url=HTTPS, json={**approval, "fields": {"068": ["value"]}},
                      headers=csrf).status_code == 409

    result = client.get(f"{PREFIX}/reservations/{reservation_id}/results/{version}",
                        base_url=HTTPS, headers=_auth_key(TOKENS[("alpha", "results")]))
    assert result.status_code == 200 and result.headers["Cache-Control"] == "no-store"
    assert result.get_json()["result"]["indicators"] == [{"code": "068", "value": 72.0, "unit": "分"}]
    assert result.get_json()["result"]["assessment_date"] == _tomorrow().isoformat()
    assert client.get(f"{PREFIX}/reservations/{reservation_id}/results/{version}",
                      base_url=HTTPS, headers=_auth_key(TOKENS[("beta", "results")])).status_code == 404
    assert client.get(f"{PREFIX}/reservations/{reservation_id}/results/{version}",
                      base_url=HTTPS, headers=_auth_key()).status_code == 403
    discovery = client.get(f"{PREFIX}/reservations/{reservation_id}", base_url=HTTPS,
                           headers=_auth_key(TOKENS[("alpha", "results")])).get_json()
    assert discovery["current_result_version"] == version

    withdraw = f"{url}/{version}"
    assert staff.delete(withdraw, base_url=HTTPS, headers=csrf,
                        json={"partner_id": "beta"}).status_code == 404
    assert staff.delete(withdraw, base_url=HTTPS, headers=csrf,
                        json={"partner_id": "alpha"}).status_code == 200
    assert client.get(f"{PREFIX}/reservations/{reservation_id}/results/{version}",
                      base_url=HTTPS, headers=_auth_key(TOKENS[("alpha", "results")])).status_code == 404
    assert client.get(f"{PREFIX}/reservations/{reservation_id}", base_url=HTTPS,
                      headers=_auth_key(TOKENS[("alpha", "results")])
                      ).get_json()["current_result_version"] is None

    with Session(engine) as sess:
        from partner_results import PartnerY4Release
        assert sess.scalar(select(func.count()).select_from(PartnerY4Release)) == 1


def test_partner_release_requires_registered_callback(world):
    application, _, tmp_path = world
    client = application.test_client()
    staff, csrf, _ = _admin(application)
    created = _reserve(client, TOKENS[("delta", "booking")], _payload(
        external_reservation_id="ext-d")).get_json()
    record = partner_reservations.get_reservation("delta", created["id"])
    pdf = tmp_path / "nocb.pdf"
    pdf.write_bytes(b"%PDF-1.4 synthetic")
    raw = {"student": {"name": "虚构合作学生", "test_date": _tomorrow().isoformat()},
           "schema_124": [{"code": "068", "label": "学习动机", "value": "55"}]}
    report_id = db.add_report(record["student_id"], _tomorrow(), str(pdf), json.dumps(raw))
    db.save_interpretation(report_id, "虚构解读")
    round_id = _ready_round(record["student_id"], report_id, pdf)
    reply = staff.post(f"{INTERNAL}/reservations/{created['id']}/releases", base_url=HTTPS,
                       headers=csrf, json={"partner_id": "delta", "round_id": round_id,
                                           "report_id": report_id, "approval_reference": "REF-D",
                                           "fields": {"068": ["value"]}})
    assert reply.status_code == 409 and reply.get_json()["error"] == "Partner callback is not configured"


def test_partner_delivery_cli_and_state_after_withdrawal(world, monkeypatch):
    application, _, tmp_path = world
    client = application.test_client()
    staff, csrf, _ = _admin(application)
    created = _reserve(client, TOKENS[("alpha", "booking")], _payload()).get_json()
    record = partner_reservations.get_reservation("alpha", created["id"])
    pdf = tmp_path / "deliver.pdf"
    pdf.write_bytes(b"%PDF-1.4 synthetic")
    raw = {"student": {"name": "虚构合作学生", "test_date": _tomorrow().isoformat()},
           "schema_124": [{"code": "068", "label": "学习动机", "value": "66"}]}
    report_id = db.add_report(record["student_id"], _tomorrow(), str(pdf), json.dumps(raw))
    db.save_interpretation(report_id, "虚构解读")
    round_id = _ready_round(record["student_id"], report_id, pdf)
    url = f"{INTERNAL}/reservations/{created['id']}/releases"
    version = staff.post(url, base_url=HTTPS, headers=csrf, json={
        "partner_id": "alpha", "round_id": round_id, "report_id": report_id,
        "approval_reference": "REF-CLI", "fields": {"068": ["value"]}}).get_json()["version"]

    sent = []
    import partner_results
    monkeypatch.setattr(partner_results, "_send_callback",
                        lambda url_, secret, body: sent.append((url_, json.loads(body))) or True)
    out = application.test_cli_runner().invoke(args=["partner-y4-deliver", "--limit", "5"])
    assert out.exit_code == 0 and "Processed 1 event(s)." in out.output
    [(target, event)] = sent
    assert target == "https://alpha.example/y4"
    assert set(event) == {"type", "event_id", "reservation_id", "external_reservation_id", "version"}
    assert event["version"] == version and event["type"] == "y4.result.ready"
    assert re.fullmatch(r"[a-f0-9]{32}", event["event_id"])

    assert staff.delete(f"{url}/{version}", base_url=HTTPS, headers=csrf,
                        json={"partner_id": "alpha"}).status_code == 200
    sent.clear()
    out = application.test_cli_runner().invoke(args=["partner-y4-deliver", "--limit", "5"])
    assert out.exit_code == 0 and sent == []


def test_partner_availability_shares_office_capacity_with_public_booking(world):
    application, _, _ = world
    client = application.test_client()
    location = db.get_default_location_id()
    slot = f"{_tomorrow().isoformat()}T15:00:00+08:00"
    appointment = datetime.fromisoformat(slot).replace(tzinfo=None)
    filled = 0
    while True:
        try:
            db.add_booking(f"虚构占位 {filled + 1}", appointment, location_id=location,
                           capacity=db.SLOT_CAPACITY)
            filled += 1
        except db.SlotUnavailable:
            break
    assert filled == db.SLOT_CAPACITY

    availability = client.get(
        PREFIX + f"/availability?location_id={location}&date={_tomorrow().isoformat()}",
        base_url=HTTPS, headers=_auth_key()).get_json()
    closed = next(row for row in availability["slots"] if row["appointment_time"] == slot)
    assert closed == {"appointment_time": slot, "is_available": False}
    partner = _reserve(client, TOKENS[("beta", "booking")],
                       _payload(external_reservation_id="ext-full", appointment_time=slot))
    assert partner.status_code == 409 and partner.get_json() == {"error": "slot_unavailable"}
    public = client.post("/api/booking", json={"appointment_time": slot[:19], "location_id": location,
                                               "student_name": "虚构家长"})
    assert public.status_code == 409


@pytest.mark.xfail(reason="F19-03: E4 缓存只按解读文本哈希失效，原始数据改动后仍返回旧协议",
                   strict=False)
def test_e4_cache_invalidates_after_report_value_edit(world, monkeypatch):
    application, _, tmp_path = world
    client, api_v1 = _v1_client(application, monkeypatch)
    fx = _seed_v1_fixtures(tmp_path)
    monkeypatch.setattr(api_v1, "BASE_DIR", tmp_path)
    calls = {"n": 0}

    def fake_core(*_a, **_kw):
        calls["n"] += 1
        return {"ok": True, "content_md": f"# 协议 {calls['n']}",
                "stats": {"step2": [{"model": "m"}], "step3": {"model": "m"}}}

    monkeypatch.setattr(api_v1, "_generate_e4_protocol_core", fake_core)
    api_v1._E4_CACHE.clear()
    headers = {"Authorization": "Bearer " + V1_KEY}
    client.get(f"/api/v1/reports/{fx['report']}/e4-protocol", headers=headers)
    with Session(db.engine) as sess:
        record = sess.get(db.Report, fx["report"])
        raw = json.loads(record.data_json)
        raw["schema_124"][0]["value"] = "31"
        record.data_json = json.dumps(raw, ensure_ascii=False)
        sess.commit()
    reply = client.get(f"/api/v1/reports/{fx['report']}/e4-protocol", headers=headers)
    assert reply.headers["X-Cache"] == "MISS" and calls["n"] == 2


@pytest.mark.xfail(reason="F19-02: /api/v1 未知路径与非法负数 ID 返回 405 HTML（显式 OPTIONS 兜底规则）",
                   strict=False)
def test_unknown_v1_path_returns_json_404(world, monkeypatch):
    application, _, _ = world
    client, _ = _v1_client(application, monkeypatch)
    headers = {"Authorization": "Bearer " + V1_KEY}
    reply = client.get("/api/v1/does-not-exist", headers=headers)
    assert reply.status_code == 404 and reply.is_json
    assert reply.get_json()["code"] == "NOT_FOUND"


@pytest.mark.xfail(reason="F19-01: /api/docs 仍写 8 个端点，未覆盖两个 Growth Talk 端点",
                   strict=False)
def test_api_docs_endpoint_count_matches_registry(world):
    application, _, _ = world
    html = application.test_client().get("/api/docs").get_data(as_text=True)
    undocumented = {str(rule) for rule in application.url_map.iter_rules()
                    if str(rule).startswith("/api/v1/") and "growth-talk" in str(rule)}
    assert undocumented, "registry has no Growth Talk rules"
    assert all(path in html for path in ("growth-talk-reports",))
    assert "共提供 10 个端点" in html
