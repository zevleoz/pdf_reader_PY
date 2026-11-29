# -*- coding: utf-8 -*-
"""Flash 10 验收：学生档案（legacy 只读 tab）与 Y4 单文件上传链路。

覆盖 ``/students/<code>``、``/students/<code>/api/*``、``/api/students/<id>/reports``
与 SPA Y4 上传共用的 18 条路由：权限矩阵、载荷契约、Y4 读取/重试/生成/取件、
新一轮记录切换、以及 legacy 批量记录与 SPA 的口径差异。

全部用临时 SQLite 与合成学生；Y4 视觉读取固定打桩，不调用任何模型。
"""
from __future__ import annotations

import io
import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from flask import Flask
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import app_utils
import db as _db
import growth_talk_store  # noqa: F401  —— 档案页 First Touch 卡要读 copilot_sessions
import questionnaire_store as qs
import y4_upload as y4
from blueprints import reports as reports_bp
from blueprints import students as students_bp
from blueprints import workspace as workspace_bp

PDF = b"%PDF-1.4\n%flash10\n"
PHONE = "13800000000"
EMAIL = "student@example.com"


# ---------------------------------------------------------------------------
# 夹具
# ---------------------------------------------------------------------------
@pytest.fixture()
def env(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/flash10.db")
    _db.Base.metadata.create_all(engine)
    qs.ensure_indexes(bind=engine)
    monkeypatch.setattr(_db, "engine", engine)
    monkeypatch.setattr(qs, "engine", engine)
    app_utils._SESSION_USER_CACHE.clear()

    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setattr(y4, "DATA_DIR", data)
    monkeypatch.setattr(y4, "JOB_FILE", data / "_job.json")
    monkeypatch.setattr(y4, "_WORKER_LOCK", data / "_y4worker.lock")
    monkeypatch.setattr(reports_bp, "UPLOAD_DIR", data / "_uploads")
    monkeypatch.setattr(y4, "_sleep", lambda _s: None)
    monkeypatch.setattr(y4, "_six_am", lambda _rid: None)
    spawned = []
    monkeypatch.setattr(y4, "spawn_worker", lambda: spawned.append(1) or True)

    # 每次读取返回该槽位的合成数值；plan 控制失败与 PDF 内姓名。
    calls = []
    plan = {"fail": set(), "name": None}

    def fake_extract(_pdf, slot, _workdir, _file_name=""):
        calls.append(slot)
        if slot in plan["fail"]:
            raise RuntimeError("视觉读取失败(模拟)")
        values = {c: str(10 + i) for i, c in enumerate(y4.slot_codes(slot))}
        return {"values": values, "student": {"name": plan["name"] or "虚构学生"},
                "b3_detail": None, "vision": {}}

    monkeypatch.setattr(y4, "extract_slot", fake_extract)

    pdf_dir = tmp_path / "six_am_pdfs"
    monkeypatch.setenv("SIX_AM_PDF_DIR", str(pdf_dir))

    root = students_bp.__file__.rsplit("/blueprints/", 1)[0]
    app = Flask(__name__, template_folder=root + "/templates")
    app.secret_key = "test"
    app.config["TESTING"] = True
    for module in (students_bp, reports_bp, workspace_bp):
        app.register_blueprint(module.bp)
    app.jinja_env.filters["dt_short"] = app_utils.dt_short
    app.context_processor(lambda: {"csrf_token": lambda: "tok"})
    app_utils.register_admin_context(app)
    app_utils.register_front_desk_guard(app)

    ids = SimpleNamespace(
        admin=_db.create_user("f10-admin", "pw-123456", "admin"),
        mine=_db.create_user("f10-mine", "pw-123456", "advisor", advisor_name="Mine"),
        other=_db.create_user("f10-other", "pw-123456", "advisor", advisor_name="Other"),
        viewer=_db.create_user("f10-view", "pw-123456", "viewer"),
        full=_db.create_user("f10-full", "pw-123456", "viewer", detail_level="full"),
        front=_db.create_user("f10-front", "pw-123456", "front", office_id=1),
    )
    app_utils._SESSION_USER_CACHE.clear()
    e = SimpleNamespace(app=app, data=data, calls=calls, plan=plan, spawned=spawned,
                        pdf_dir=pdf_dir, engine=engine, **vars(ids))
    yield e
    app_utils._SESSION_USER_CACHE.clear()
    engine.dispose()


def cli(env, user_id, role, advisor=""):
    c = env.app.test_client()
    with c.session_transaction() as s:
        s["user_id"] = user_id
        s["role"] = role
        s["advisor_name"] = advisor
    return c


def admin(env):
    return cli(env, env.admin, "admin")


def mk_student(name="虚构学生", advisor="Mine", phone=PHONE, email=EMAIL):
    sid = _db.create_student(name, grade="高二", school="示例中学", phone=phone,
                             advisor_name=advisor)
    with Session(_db.engine) as sess:
        sess.execute(_db.Student.__table__.update().where(_db.Student.id == sid)
                     .values(email=email))
        sess.commit()
    st = _db.get_student(sid)
    st["code"] = st["student_code"]
    return st


def mk_report(sid, when=date(2026, 10, 2), raw=None, pdf_path="out.pdf"):
    data = raw if raw is not None else {
        "student": {"name": "虚构学生"},
        "schema_124": [
            {"code": "002", "label": "认知能力百分位", "value": "90", "source_pdf": "A2"},
            {"code": "011", "label": "情绪稳定性-自尊得分", "value": "3", "source_pdf": "A2"},
            {"code": "041", "label": "体质健康-BMI", "value": "22", "source_pdf": "B4"},
            {"code": "080", "label": "职业兴趣-研究型得分", "value": None, "source_pdf": "B6"},
        ],
        "pdf_titles": ["A2", "B4", "B6"],
    }
    return _db.add_report(sid, when, pdf_path, json.dumps(data, ensure_ascii=False))


def mk_booking(sid, name="虚构学生"):
    with Session(_db.engine) as sess:
        b = _db.Booking(student_name=name, student_id=sid, student_email=EMAIL,
                        student_phone=PHONE, appointment_time=datetime(2026, 10, 2, 10, 0),
                        status="completed", notes="家长补充说明：最近抗拒上学",
                        advisor_name="Mine", school="示例中学", source="parent",
                        requester_name="家长")
        sess.add(b)
        sess.commit()
        return b.id


def mk_six_am(sid, rid, version=1):
    profile = {
        "schema": "6am.v0.6", "report_id": rid, "version": version,
        "student": {"name": "虚构学生", "grade": "高二"},
        "dims": {"A1": {"level": "风险", "evidence": ["Y4 A1 自主性偏低"]}},
        "gaps": {"family_complaint": {"text": "家长说孩子抗拒上学，情绪波动大"}},
        "answers": [{"q": "A1.1", "result": "confirm", "text": "几乎都由家长安排"}],
    }
    return _db.add_six_am_profile(sid, rid, json.dumps(profile, ensure_ascii=False),
                                  version=version)


def upload_chunks(env, c, slot, upload_id, data=PDF):
    r = c.post("/api/upload/chunk", data={
        "key": slot, "upload_id": upload_id, "chunk_index": 0, "total_chunks": 1,
        "chunk": (io.BytesIO(data), "x.pdf")}, content_type="multipart/form-data")
    assert r.status_code == 200, r.get_json()


def start_read(env, c, st, slot, data=PDF, uid=None):
    uid = uid or f"u{len(env.calls)}{slot}{st['id']}"
    upload_chunks(env, c, slot, uid, data)
    return c.post(f"/students/{st['code']}/api/y4/read",
                  json={"slot": slot, "upload_id": uid, "file_name": f"{slot}.pdf"})


def status(c, st):
    r = c.get(f"/students/{st['code']}/api/y4/status")
    assert r.status_code == 200, r.get_data(as_text=True)
    return r.get_json()


def run_worker():
    y4.run_worker(poll_seconds=0)


# ---------------------------------------------------------------------------
# 1. 认证与授权矩阵
# ---------------------------------------------------------------------------
LEGACY_READS = ("profile", "reports", "questionnaires", "bookings", "minutes", "six-am")


def test_anonymous_is_redirected_and_api_envelope_is_401(env):
    st = mk_student()
    anon = env.app.test_client()
    assert anon.get(f"/students/{st['code']}").status_code == 302
    for tail in LEGACY_READS:
        r = anon.get(f"/students/{st['code']}/api/{tail}")
        assert r.status_code == 302, tail
        assert r.headers["Location"].startswith("/login?next="), tail
    assert anon.get(f"/students/{st['code']}/api/y4/status").status_code == 302
    assert anon.get(f"/students/{st['code']}/api/six-am/pdf-status").status_code == 302
    r = anon.get(f"/api/students/{st['id']}/reports")
    assert r.status_code == 401 and r.get_json() == {"ok": False, "error": "未登录"}


def test_advisor_scope_denies_every_assigned_route(env):
    st = mk_student(advisor="Other")
    c = cli(env, env.mine, "advisor", "Mine")
    assert c.get(f"/students/{st['code']}").status_code == 403
    for tail in LEGACY_READS:
        r = c.get(f"/students/{st['code']}/api/{tail}")
        assert r.status_code == 403, tail
        assert r.get_json()["error"] == "无权访问该学生", tail
    for path in (f"/students/{st['code']}/api/y4/status",
                 f"/students/{st['code']}/api/six-am/pdf-status",
                 f"/students/{st['code']}/api/y4/build/file",
                 f"/students/{st['code']}/api/y4/slots/A2/file"):
        assert c.get(path).status_code == 403, path
    assert c.post(f"/students/{st['code']}/api/y4/build").status_code == 403
    assert c.post(f"/students/{st['code']}/api/y4/read", json={}).status_code == 403
    assert c.post(f"/students/{st['code']}/api/six-am/1/pdf").status_code == 403
    assert c.get(f"/api/students/{st['id']}/reports").status_code == 403
    # 别的顾问（scope=own 且名下）仍可读同一条记录
    assert cli(env, env.other, "advisor", "Other").get(
        f"/students/{st['code']}/api/bookings").status_code == 200


def test_viewer_reads_but_writes_are_denied(env):
    st = mk_student()
    rid = mk_report(st["id"])
    mk_six_am(st["id"], rid)
    v = cli(env, env.viewer, "viewer")
    for tail in LEGACY_READS:
        assert v.get(f"/students/{st['code']}/api/{tail}").status_code == 200, tail
    assert v.get(f"/students/{st['code']}/api/y4/status").status_code == 200
    assert v.get(f"/students/{st['code']}/api/six-am/pdf-status").status_code == 200
    assert v.get(f"/api/students/{st['id']}/reports").status_code == 200
    for path in (f"/students/{st['code']}/api/y4/build",
                 f"/students/{st['code']}/api/y4/new-round",
                 f"/students/{st['code']}/api/y4/jobs/1/retry",
                 f"/students/{st['code']}/api/six-am/1/pdf"):
        r = v.post(path, json={})
        assert r.status_code == 403, path
        assert r.get_json()["error"] == "只读账号无权执行此操作", path
    assert env.spawned == []


def test_front_desk_is_blocked_by_guard(env):
    st = mk_student()
    f = cli(env, env.front, "front")
    r = f.get(f"/students/{st['code']}/api/y4/status")
    assert r.status_code == 403
    assert r.get_json()["error"] == "前台账号只能处理预约与账号交接"
    assert f.get(f"/students/{st['code']}").status_code == 403
    assert f.get(f"/api/students/{st['id']}/reports").status_code == 403


def test_unknown_student_code_is_404_and_unknown_id_is_empty(env):
    c = admin(env)
    for tail in LEGACY_READS + ("y4/status", "six-am/pdf-status"):
        r = c.get(f"/students/Y4-9999/api/{tail}")
        assert r.status_code == 404, tail
        assert r.get_json() == {"ok": False, "error": "学生不存在"}, tail
    assert c.get("/students/Y4-9999").status_code == 404
    r = c.get("/api/students/999999/reports")
    assert r.status_code == 200 and r.get_json() == {"ok": True, "reports": []}


# ---------------------------------------------------------------------------
# 2. 档案页与 legacy tab 载荷
# ---------------------------------------------------------------------------
def test_student_page_masks_contact_for_summary(env):
    st = mk_student()
    full = cli(env, env.full, "viewer")
    body = full.get(f"/students/{st['code']}").get_data(as_text=True)
    assert EMAIL in body and PHONE in body
    for label in ("画像", "报告", "问卷", "预约", "纪要", "6AM", "First Touch"):
        assert label in body
    summary = cli(env, env.viewer, "viewer")
    masked = summary.get(f"/students/{st['code']}").get_data(as_text=True)
    assert EMAIL not in masked and PHONE not in masked
    assert "虚构学生" in masked


def test_reports_payload_has_b3_flag(env):
    st = mk_student()
    with_b3 = mk_report(st["id"], raw={"student": {"name": "虚构学生"},
                                       "pdf_titles": ["A2", "B3"],
                                       "schema_124": []})
    without = mk_report(st["id"], raw={"student": {"name": "虚构学生"},
                                       "pdf_titles": ["A2"], "schema_124": []})
    body = admin(env).get(f"/api/students/{st['id']}/reports").get_json()
    by_id = {r["id"]: r for r in body["reports"]}
    assert by_id[with_b3]["has_b3"] is True and by_id[without]["has_b3"] is False
    # 同一份数据从 code 路由取，字段与顺序一致
    same = admin(env).get(f"/students/{st['code']}/api/reports").get_json()
    assert same["reports"] == body["reports"]


def test_profile_payload_groups_totals_and_empty_state(env):
    st = mk_student()
    c = admin(env)
    empty = c.get(f"/students/{st['code']}/api/profile").get_json()
    assert empty == {"ok": True, "report": None, "groups": [], "total": 0,
                     "questionnaire_scores": []}
    rid = mk_report(st["id"])
    body = c.get(f"/students/{st['code']}/api/profile").get_json()
    assert body["report"]["id"] == rid and body["report"]["report_date"] == "2026-10-02"
    assert body["total"] == 4
    codes = [it["code"] for g in body["groups"] for it in g["items"]]
    assert sorted(codes) == ["002", "011", "041", "080"]
    assert all(g["items"] for g in body["groups"])
    blank = next(it for g in body["groups"] for it in g["items"] if it["code"] == "080")
    assert blank["value"] is None                          # 未上传保持 null
    summary = cli(env, env.viewer, "viewer")
    assert summary.get(f"/students/{st['code']}/api/profile").get_json()[
        "questionnaire_scores"] == []
    # 最新报告的判定口径：/api/profile 按 created_at，SPA 按 report_date
    later_date = mk_report(st["id"], when=date(2026, 11, 30), raw={
        "student": {"name": "虚构学生"}, "pdf_titles": ["A2"], "schema_124": []})
    with Session(_db.engine) as sess:
        sess.get(_db.Report, later_date).created_at = datetime.utcnow() - timedelta(days=3)
        sess.commit()
    legacy = c.get(f"/students/{st['code']}/api/profile").get_json()["report"]["id"]
    spa = c.get(f"/api/profiling/students/{st['code']}").get_json()["latest_report"]["id"]
    assert legacy == rid and spa == later_date               # F10-02 证据


def test_questionnaires_and_minutes_summary_contract(env):
    st = mk_student()
    _db.add_minutes(st["id"], None, "逐字稿", "纪要正文")
    full = cli(env, env.full, "viewer")
    assert full.get(f"/students/{st['code']}/api/minutes").get_json()[
        "minutes"][0]["minutes_text"] == "纪要正文"
    summary = cli(env, env.viewer, "viewer")
    assert summary.get(f"/students/{st['code']}/api/minutes").get_json() == {
        "ok": True, "minutes": [], "restricted": True}
    q = summary.get(f"/students/{st['code']}/api/questionnaires").get_json()
    assert q == {"ok": True, "enabled": True, "assignments": [], "restricted": True}
    assert "restricted" not in full.get(
        f"/students/{st['code']}/api/questionnaires").get_json()


def test_bookings_payload_is_scoped_and_masks_contact(env):
    st = mk_student()
    other = mk_student(name="别的学生", advisor="Other")
    mine_bid = mk_booking(st["id"])
    mk_booking(other["id"], name="别的学生")
    full = cli(env, env.full, "viewer")
    body = full.get(f"/students/{st['code']}/api/bookings").get_json()["bookings"]
    assert [b["id"] for b in body] == [mine_bid]
    row = body[0]
    assert (row["student_email"], row["student_phone"]) == (EMAIL, PHONE)
    assert row["notes"].startswith("家长补充说明") and row["source"] == "parent"
    summary = cli(env, env.viewer, "viewer")
    masked = summary.get(f"/students/{st['code']}/api/bookings").get_json()["bookings"][0]
    assert (masked["student_email"], masked["student_phone"]) == ("", "")
    assert masked["notes"] == row["notes"]


def test_six_am_tab_returns_full_profile_to_summary(env):
    st = mk_student()
    rid = mk_report(st["id"])
    pid = mk_six_am(st["id"], rid)
    summary = cli(env, env.viewer, "viewer")
    body = summary.get(f"/students/{st['code']}/api/six-am").get_json()
    assert [p["id"] for p in body["profiles"]] == [pid]
    prof = body["profiles"][0]
    assert set(prof) == {"id", "report_id", "version", "created_at", "profile"}
    # F10-03 证据：概要账号（detail_level=summary）仍拿到完整访谈内容
    assert prof["profile"]["gaps"]["family_complaint"]["text"]
    assert prof["profile"]["answers"][0]["text"]
    assert "restricted" not in prof


# ---------------------------------------------------------------------------
# 3. 6AM PDF 取件（本工作单负责的入口）
# ---------------------------------------------------------------------------
def test_summary_advisor_can_read_and_export_six_am(env):
    """detail_level=summary 的顾问仍可读 6AM 档案并生成/下载 6AM PDF（F10-03 证据）。"""
    st = mk_student(advisor="Mine")
    rid = mk_report(st["id"])
    pid = mk_six_am(st["id"], rid)
    uid = _db.create_user("f10-sum-adv", "pw-123456", "advisor", advisor_name="Mine",
                          detail_level="summary")
    app_utils._SESSION_USER_CACHE.clear()
    c = cli(env, uid, "advisor", "Mine")
    profiles = c.get(f"/students/{st['code']}/api/six-am").get_json()["profiles"]
    assert profiles[0]["profile"]["gaps"]["family_complaint"]["text"]
    assert c.post(f"/students/{st['code']}/api/six-am/{pid}/pdf").status_code == 200
    assert c.get(f"/students/{st['code']}/api/six-am/{pid}/pdf/file").status_code == 200


def test_six_am_pdf_status_generate_and_file(env):
    st = mk_student()
    rid = mk_report(st["id"])
    pid = mk_six_am(st["id"], rid)
    c = admin(env)
    items = c.get(f"/students/{st['code']}/api/six-am/pdf-status").get_json()["items"]
    assert [(i["profile_id"] if "profile_id" in i else i["id"], i["state"]) for i in items] \
        == [(pid, "missing")]
    assert items[0]["report_date"] == "2026-10-02"
    assert c.get(f"/students/{st['code']}/api/six-am/{pid}/pdf/file").status_code == 404
    r = c.post(f"/students/{st['code']}/api/six-am/{pid}/pdf")
    assert r.status_code == 200 and r.get_json()["item"]["state"] == "ready"
    preview = c.get(f"/students/{st['code']}/api/six-am/{pid}/pdf/file")
    assert preview.status_code == 200 and preview.mimetype == "application/pdf"
    assert preview.data.startswith(b"%PDF") and "inline" in preview.headers["Content-Disposition"]
    dl = c.get(f"/students/{st['code']}/api/six-am/{pid}/pdf/file?download=1")
    assert "attachment" in dl.headers["Content-Disposition"] and dl.data == preview.data
    # 跨学生按 404
    other = mk_student(name="别的学生", advisor="Other")
    assert c.get(f"/students/{other['code']}/api/six-am/{pid}/pdf/file").status_code == 404
    assert c.post(f"/students/{other['code']}/api/six-am/{pid}/pdf").status_code == 404


# ---------------------------------------------------------------------------
# 4. Y4 上传链路
# ---------------------------------------------------------------------------
def test_y4_status_before_any_upload(env):
    st = mk_student()
    s = status(admin(env), st)
    assert s["ok"] is True and s["report_id"] is None and s["round_id"] is None
    assert list(s["slots"]) == ["A2", "B3", "B4", "B6"]
    assert all(v["state"] == "empty" and v["has_file"] is False and "file_path" not in v
               for v in s["slots"].values())
    assert s["build"]["state"] == "none" and s["build"]["pdf_ready"] is False
    assert s["edited_codes_by_slot"] == {"A2": [], "B3": [], "B4": [], "B6": []}


def test_y4_read_flow_and_slot_file(env):
    st = mk_student()
    c = admin(env)
    r = start_read(env, c, st, "A2")
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["position"] == 1 and env.spawned
    queued = status(c, st)
    assert queued["slots"]["A2"]["state"] == "queued"
    assert queued["slots"]["B3"]["state"] == "empty"
    run_worker()
    s = status(c, st)
    assert s["slots"]["A2"]["state"] == "done" and s["report_id"]
    assert s["slots"]["A2"]["file_name"] == "A2.pdf" and s["slots"]["A2"]["has_file"] is True
    assert s["slots"]["A2"]["name_mismatch"] is False
    f = c.get(f"/students/{st['code']}/api/y4/slots/A2/file")
    assert f.status_code == 200 and f.mimetype == "application/pdf"
    assert f.data == PDF and "inline" in f.headers["Content-Disposition"]
    assert c.get(f"/students/{st['code']}/api/y4/slots/B3/file").status_code == 404
    assert c.get(f"/students/{st['code']}/api/y4/slots/Z9/file").status_code == 400
    # slot 大小写不敏感（取件），读取入口同样归一化
    assert c.get(f"/students/{st['code']}/api/y4/slots/a2/file").status_code == 200


def test_y4_read_rejects_bad_input_and_leaves_no_job(env):
    st = mk_student()
    c = admin(env)
    base = f"/students/{st['code']}/api/y4/read"
    assert c.post(base, json={"slot": "Z9", "upload_id": "u1"}).status_code == 400
    assert c.post(base, json={"slot": "A2", "upload_id": "../../etc"}).status_code == 400
    r = c.post(base, json={"slot": "A2", "upload_id": "nothing"})
    assert r.status_code == 400 and "上传数据" in r.get_json()["error"]
    uid = "bad-upload-1"
    upload_chunks(env, c, "A2", uid, b"not a pdf")
    bad = c.post(base, json={"slot": "A2", "upload_id": uid, "file_name": "x.pdf"})
    assert bad.status_code == 400 and "PDF" in bad.get_json()["error"]
    assert y4.pending_jobs() == [] and env.spawned == []
    # 观察到的现状：被拒绝的上传分片目录留在 _uploads 里（F10-05）
    assert (env.data / "_uploads" / uid).is_dir()
    # 同槽位重复提交 → 409，不产生第二个任务
    assert start_read(env, c, st, "A2").status_code == 200
    assert start_read(env, c, st, "A2").status_code == 409
    assert len(y4.pending_jobs()) == 1


def test_y4_retry_and_build_lifecycle(env):
    st = mk_student()
    c = admin(env)
    env.plan["fail"] = {"B3"}
    start_read(env, c, st, "B3")
    run_worker()
    slot = status(c, st)["slots"]["B3"]
    assert slot["state"] == "failed" and slot["job_id"]
    env.plan["fail"] = set()
    r = c.post(f"/students/{st['code']}/api/y4/jobs/{slot['job_id']}/retry")
    assert r.status_code == 200 and r.get_json()["position"] == 1
    run_worker()
    assert status(c, st)["slots"]["B3"]["state"] == "done"
    # 旧失败任务仍可再重试（每次都会再排一次读取）；已成功的新任务不可重试
    assert c.post(f"/students/{st['code']}/api/y4/jobs/{slot['job_id']}/retry").status_code == 200
    assert c.post(f"/students/{st['code']}/api/y4/jobs/99999/retry").status_code == 404
    run_worker()
    done_job = y4.last_failed_read_jobs(status(c, st)["round_id"])
    assert done_job == {}                       # 成功读取后不再有可重试任务
    assert status(c, st)["slots"]["B3"]["state"] == "done"
    # 生成前/后
    assert c.get(f"/students/{st['code']}/api/y4/build/file").status_code == 404

    def fake_render(_snap):
        out = env.data / "out"
        out.mkdir(exist_ok=True)
        (out / "v1.pdf").write_bytes(b"%PDF-1 v1")
        (out / "v2.pdf").write_bytes(b"%PDF-1 v2")
        return out / "v1.pdf", out / "v2.pdf"

    env.app.view_functions["students.api_y4_build"]  # 仅确认端点已注册
    original = y4._render_pdfs
    y4._render_pdfs = fake_render
    try:
        assert c.post(f"/students/{st['code']}/api/y4/build").status_code == 200
        assert status(c, st)["build"]["state"] == "queued"
        run_worker()
    finally:
        y4._render_pdfs = original
    s = status(c, st)
    assert s["build"]["state"] == "done" and s["build"]["pdf_ready"] is True
    dl = c.get(f"/students/{st['code']}/api/y4/build/file")
    assert dl.status_code == 200 and dl.data == b"%PDF-1 v2"
    assert dl.mimetype == "application/pdf"
    assert "attachment" in dl.headers["Content-Disposition"]
    legacy = c.get(f"/students/{st['code']}/api/y4/build/file?legacy=1")
    assert legacy.data == b"%PDF-1 v1"
    # 改姓名后旧 PDF 不再下发
    _db.update_student(st["id"], name="改名后同学")
    assert status(c, st)["build"]["name_stale"] is True
    assert c.get(f"/students/{st['code']}/api/y4/build/file").status_code == 409


def test_rejected_upload_leaves_chunk_dir_and_persists_round(env):
    """被拒绝的上传：分片目录残留，且 legacy 记录被顺手登记成轮次（F10-05）。"""
    st = mk_student()
    rid = mk_report(st["id"])                       # pdf_titles: A2/B4/B6
    c = admin(env)
    before = status(c, st)
    assert before["report_id"] == rid and before["slots"]["A2"]["state"] == "done"
    assert before["round_id"] is None
    uid = "bad-upload-2"
    upload_chunks(env, c, "A2", uid, b"not a pdf")
    r = c.post(f"/students/{st['code']}/api/y4/read",
               json={"slot": "A2", "upload_id": uid, "file_name": "A2.pdf"})
    assert r.status_code == 400 and "PDF" in r.get_json()["error"]
    assert (env.data / "_uploads" / uid).is_dir()    # 分片没清
    assert y4.pending_jobs() == [] and env.spawned == []
    after = status(c, st)
    assert after["round_id"] is not None             # 失败的请求也写了库
    assert after["report_id"] == rid and y4.get_round(after["round_id"])["report_id"] == rid


def test_y4_legacy_report_pdf_ready_but_download_is_404(env):
    """legacy 批量记录：status 说 pdf_ready，但 /build/file 404（F10-01）。"""
    st = mk_student()
    pdf = env.data / "legacy.pdf"
    pdf.write_bytes(b"%PDF-1 legacy")
    rid = mk_report(st["id"], pdf_path=str(pdf))
    c = admin(env)
    s = status(c, st)
    assert s["report_id"] == rid and s["build"]["pdf_ready"] is True
    r = c.get(f"/students/{st['code']}/api/y4/build/file")
    assert r.status_code == 404 and r.get_json()["error"] == "报告还没有生成"


def test_y4_new_round_resets_status_but_y4_data_keeps_old_report(env):
    st = mk_student()
    c = admin(env)
    start_read(env, c, st, "A2")
    run_worker()
    old_report = status(c, st)["report_id"]
    r = c.post(f"/students/{st['code']}/api/y4/new-round")
    assert r.status_code == 200 and r.get_json()["report_id"] is None
    s = status(c, st)
    assert s["report_id"] is None and s["round_id"] == r.get_json()["round_id"]
    assert all(v["state"] == "empty" for v in s["slots"].values())
    # 原文件属于上一轮：新轮的取件 404（记录切换后无残留）
    assert c.get(f"/students/{st['code']}/api/y4/slots/A2/file").status_code == 404
    # 但画像 tab 仍用旧报告（F10-04）
    y4data = c.get(f"/api/profiling/students/{st['code']}/y4").get_json()
    assert y4data["report"]["id"] == old_report and y4data["items"]


def test_y4_retry_accepts_job_from_a_previous_round(env):
    """旧轮次的失败任务仍可重试，结果写回旧轮次（F10-06）。"""
    st = mk_student()
    c = admin(env)
    env.plan["fail"] = {"B4"}
    start_read(env, c, st, "B4")
    run_worker()
    failed = status(c, st)["slots"]["B4"]["job_id"]
    old_round = status(c, st)["round_id"]
    new_round = c.post(f"/students/{st['code']}/api/y4/new-round").get_json()["round_id"]
    env.plan["fail"] = set()
    r = c.post(f"/students/{st['code']}/api/y4/jobs/{failed}/retry")
    assert r.status_code == 200
    run_worker()
    job = y4.get_job(r.get_json()["job_id"])
    assert job["round_id"] == old_round != new_round
    assert status(c, st)["slots"]["B4"]["state"] == "empty"  # 当前轮看不到它
    assert y4.get_round(old_round)["state"]["slots"]["B4"]["state"] == "done"
