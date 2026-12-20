"""Flash 03 前台预约与账号交接：接口审计的运行时契约测试。

覆盖 inventory「Flash 03 Front-desk and account handoff」的 4 条规则 / 4 个方法绑定，
以及 /app/handoff 页面消费的字段契约：
  GET  /api/handoff/bookings
  GET  /api/booking/<id>/handoff
  POST /api/booking/<id>/handoff/account
  POST /api/booking/<id>/handoff/reset

全部运行在 tmp_path 独立 SQLite；学生、职员、预约与密码均为合成数据。
"""
from datetime import date, datetime, timedelta

import pytest
from flask import Flask
from sqlalchemy import func

import app_utils
import db as _db
import questionnaire_store as _qs
from blueprints import tools as tools_bp
from blueprints import workspace as workspace_bp

PORTAL = "/student/login"


@pytest.fixture()
def world(tmp_path, monkeypatch):
    engine = _db.create_engine(
        f"sqlite:///{tmp_path/'flash03.db'}", connect_args={"check_same_thread": False})
    _db.Base.metadata.create_all(engine)
    monkeypatch.setattr(_db, "engine", engine)
    monkeypatch.setattr(_qs, "engine", engine)
    monkeypatch.setattr(app_utils, "_SESSION_USER_CACHE", {})
    _db.ensure_locations()
    locs = {l["name"]: l["id"] for l in _db.list_locations()}
    sh, bj = locs["上海"], locs["北京"]

    users = {
        "admin": _db.create_user("f03_admin", "pw", "admin", display_name="总管", office_id=sh),
        "adv_sh": _db.create_user("f03_adv_sh", "pw", "advisor", display_name="李顾问",
                                  advisor_name="李顾问", office_id=sh),
        "adv_bj": _db.create_user("f03_adv_bj", "pw", "advisor", display_name="王顾问",
                                  advisor_name="王顾问", office_id=bj),
        "viewer": _db.create_user("f03_viewer", "pw", "viewer", display_name="只读"),
        "front_sh": _db.create_user("f03_front_sh", "pw", "front", display_name="前台小周",
                                    office_id=sh),
        "front_bj": _db.create_user("f03_front_bj", "pw", "front", display_name="前台小王",
                                    office_id=bj),
        "front_two": _db.create_user("f03_front_two", "pw", "front", display_name="前台两店",
                                     office_ids=[sh, bj]),
        "front_none": _db.create_user("f03_front_none", "pw", "front", display_name="前台无店",
                                      office_id=sh),
    }
    # 办公室授权被管理员撤销后的前台账号
    _db.set_user_offices(users["front_none"], [])

    app = Flask(__name__)
    app.secret_key = "test-secret"
    app.register_blueprint(tools_bp.bp)
    app.register_blueprint(workspace_bp.bp)
    app_utils.register_front_desk_guard(app)
    return {"app": app, "engine": engine, "sh": sh, "bj": bj, **users}


def login(client, user_id, role, name, advisor_name="", office_id=None, scope="all"):
    with client.session_transaction() as sess:
        sess["user_id"] = user_id
        sess["username"] = name
        sess["role"] = role
        sess["display_name"] = name
        sess["advisor_name"] = advisor_name
        sess["student_scope"] = scope
        sess["detail_level"] = "full"
        sess["m1_access"] = 0
        sess["m1_admin"] = 0
        if office_id is not None:
            sess["office_id"] = office_id


def seed(engine, name, when, loc, *, student=True, status="pending", advisor=""):
    """直接落库，便于构造同名/跨办公室/已取消/无学生等边界数据。"""
    with _db.Session(engine) as sess:
        st = None
        if student:
            st = _db.Student(name=name, advisor_name=advisor or None, created_at=datetime.now())
            sess.add(st)
            sess.flush()
        b = _db.Booking(student_name=name, student_id=st.id if st else None,
                        appointment_time=when, status=status, location_id=loc,
                        advisor_name=advisor or None, source="referral",
                        requester_name="王顾问", created_at=datetime.now())
        sess.add(b)
        sess.commit()
        if st is not None:
            st.student_code = "Y4-%04d" % st.id
            sess.commit()
        return b.id, (st.id if st else None), (st.student_code if st else "")


def at(day, hour, minute=0):
    return datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=minute)


def test_handoff_list_scope_filters_and_param_contract(world):
    today = date.today()
    tomorrow = today + timedelta(days=1)
    sh, bj = world["sh"], world["bj"]
    m_sh, _, _ = seed(world["engine"], "今日上海", at(today, 10), sh, advisor="李顾问")
    m_sh2, _, _ = seed(world["engine"], "今日上海二", at(today, 11), sh, advisor="王顾问")
    m_bj, _, _ = seed(world["engine"], "今日北京", at(today, 13), bj, advisor="王顾问")
    m_next, _, _ = seed(world["engine"], "明日上海", at(tomorrow, 9), sh)
    m_cancel, _, _ = seed(world["engine"], "今日取消", at(today, 15), sh, status="cancelled")

    admin = world["app"].test_client()
    login(admin, world["admin"], "admin", "总管")

    body = admin.get("/api/handoff/bookings").get_json()
    assert body["ok"] is True and body["date"] == today.isoformat()
    assert [b["id"] for b in body["bookings"]] == [m_sh, m_sh2, m_bj]
    assert m_cancel not in {b["id"] for b in body["bookings"]}
    row = body["bookings"][0]
    # 列表行只暴露账号是否存在与用户名，不含邮箱/电话等档案字段
    assert set(row["account"]) == {"exists", "username"}
    assert {"student_id", "student_code", "appointment_slot", "location_name",
            "source_label", "requester_name", "assessor_name", "status"} <= set(row)

    assert [b["id"] for b in admin.get(
        f"/api/handoff/bookings?date={tomorrow.isoformat()}").get_json()["bookings"]] == [m_next]
    assert [b["id"] for b in admin.get(
        f"/api/handoff/bookings?loc={bj}").get_json()["bookings"]] == [m_bj]
    bad_date = admin.get("/api/handoff/bookings?date=2026-13-99")
    assert bad_date.status_code == 400 and bad_date.get_json()["error"] == "日期格式错误"
    assert bad_date.headers["Content-Type"].startswith("application/json")
    assert admin.get("/api/handoff/bookings?loc=abc").status_code == 400
    assert admin.get("/api/handoff/bookings?loc=999999").status_code == 404
    assert admin.head("/api/handoff/bookings").status_code == 200
    assert "GET" in admin.options("/api/handoff/bookings").headers["Allow"]

    anon = world["app"].test_client()
    assert anon.get("/api/handoff/bookings").status_code == 401

    adv = world["app"].test_client()
    login(adv, world["adv_sh"], "advisor", "李顾问", "李顾问", sh, scope="own")
    adv_rows = adv.get("/api/handoff/bookings").get_json()["bookings"]
    assert [b["id"] for b in adv_rows] == [m_sh]
    assert {b["advisor_name"] for b in adv_rows} == {"李顾问"}

    # 前台：只返回本办公室当日预约，date/loc 参数被忽略
    front = world["app"].test_client()
    login(front, world["front_sh"], "front", "前台小周", office_id=sh, scope="none")
    assert [b["id"] for b in front.get("/api/handoff/bookings").get_json()["bookings"]] == \
        [m_sh, m_sh2]
    assert [b["id"] for b in front.get(
        f"/api/handoff/bookings?date={tomorrow.isoformat()}&loc={bj}").get_json()["bookings"]] == \
        [m_sh, m_sh2]
    assert front.get("/api/handoff/bookings").get_json()["date"] == today.isoformat()

    # 多办公室前台看到两个办公室；撤权后的前台收到明确的 403
    two = world["app"].test_client()
    login(two, world["front_two"], "front", "前台两店", office_id=sh, scope="none")
    assert {b["id"] for b in two.get("/api/handoff/bookings").get_json()["bookings"]} == \
        {m_sh, m_sh2, m_bj}

    none = world["app"].test_client()
    login(none, world["front_none"], "front", "前台无店", scope="none")
    missing_office = none.get("/api/handoff/bookings")
    assert missing_office.status_code == 403
    assert missing_office.get_json()["error"] == "当前账号未配置办公室"

    viewer = world["app"].test_client()
    login(viewer, world["viewer"], "viewer", "只读", scope="all")
    assert viewer.get("/api/handoff/bookings").status_code == 403


def test_handoff_detail_payload_and_access_matrix(world):
    today = date.today()
    tomorrow = today + timedelta(days=1)
    sh, bj = world["sh"], world["bj"]
    m_sh, sid, code = seed(world["engine"], "今日上海", at(today, 10), sh, advisor="李顾问")
    m_bj, _, _ = seed(world["engine"], "今日北京", at(today, 13), bj, advisor="王顾问")
    m_next, _, _ = seed(world["engine"], "明日上海", at(tomorrow, 9), sh)
    m_cancel, _, _ = seed(world["engine"], "今日取消", at(today, 15), sh, status="cancelled")

    admin = world["app"].test_client()
    login(admin, world["admin"], "admin", "总管")
    r = admin.get(f"/api/booking/{m_sh}/handoff")
    booking = r.get_json()["booking"]
    assert r.status_code == 200 and booking["id"] == m_sh
    assert booking["student_id"] == sid and booking["student_code"] == code
    assert booking["portal_url"] == PORTAL
    assert set(booking["account"]) == {"exists", "username", "is_active", "created_at"}
    assert booking["account"] == {"exists": False, "username": "", "is_active": 0,
                                  "created_at": None}
    assert booking["source_label"] == "顾问预约"
    assert booking["appointment_date"] == today.isoformat()
    assert booking["appointment_slot"] == "10:00"
    assert "student_phone" not in booking and "notes" not in booking
    assert admin.head(f"/api/booking/{m_sh}/handoff").status_code == 200

    adv = world["app"].test_client()
    login(adv, world["adv_sh"], "advisor", "李顾问", "李顾问", sh, scope="own")
    assert adv.get(f"/api/booking/{m_sh}/handoff").status_code == 200
    assert adv.get(f"/api/booking/{m_bj}/handoff").status_code == 403

    front = world["app"].test_client()
    login(front, world["front_sh"], "front", "前台小周", office_id=sh, scope="none")
    assert front.get(f"/api/booking/{m_sh}/handoff").status_code == 200
    assert front.get(f"/api/booking/{m_bj}/handoff").status_code == 403
    assert front.get(f"/api/booking/{m_next}/handoff").status_code == 403
    cancelled = front.get(f"/api/booking/{m_cancel}/handoff")
    assert cancelled.status_code == 403 and cancelled.get_json()["error"] == "该预约已取消"
    missing = front.get("/api/booking/999999/handoff")
    assert missing.status_code == 404 and missing.get_json()["error"] == "预约不存在"

    anon = world["app"].test_client()
    assert anon.get(f"/api/booking/{m_sh}/handoff").status_code == 401

    # 未关联学生的历史预约：详情可读，但账号操作被明确拒绝
    detached, _, _ = seed(world["engine"], "无学生预约", at(today, 16), sh, student=False)
    body = admin.get(f"/api/booking/{detached}/handoff").get_json()["booking"]
    assert body["student_id"] is None and body["student_code"] == ""
    assert body["account"]["exists"] is False
    issued = admin.post(f"/api/booking/{detached}/handoff/account")
    assert issued.status_code == 400
    assert issued.get_json()["error"] == "该预约尚未关联学生"
    assert admin.post(f"/api/booking/{detached}/handoff/reset").status_code == 400


def test_account_issue_retry_and_reset_effects(world):
    today = date.today()
    bid, sid, _ = seed(world["engine"], "交接学生", at(today, 10), world["sh"])

    front = world["app"].test_client()
    login(front, world["front_sh"], "front", "前台小周", office_id=world["sh"], scope="none")

    first = front.post(f"/api/booking/{bid}/handoff/account")
    body = first.get_json()
    assert first.status_code == 200 and body["created"] is True
    assert body["student_id"] == sid and body["booking_id"] == bid
    assert body["username"] and body["password"] and body["portal_url"] == PORTAL
    assert body["created"] is True and body["password"]

    retry = front.post(f"/api/booking/{bid}/handoff/account").get_json()
    assert retry["created"] is False and retry["password"] is None
    assert retry["username"] == body["username"]
    with _db.Session(world["engine"]) as sess:
        assert sess.query(_qs.StudentAccount).filter_by(student_id=sid).count() == 1

    detail = front.get(f"/api/booking/{bid}/handoff").get_json()["booking"]
    assert detail["account"]["exists"] is True
    assert detail["account"]["username"] == body["username"]
    assert detail["account"]["is_active"] == 1

    reset = front.post(f"/api/booking/{bid}/handoff/reset")
    payload = reset.get_json()
    assert reset.status_code == 200 and payload["ok"] is True
    assert payload["username"] == body["username"]
    assert payload["password"] and payload["password"] != body["password"]
    assert payload["portal_url"] == PORTAL

    # 旧密码立即失效，新密码可登录（交接给 Flash 04 的登录契约）
    assert _qs.verify_student_login(body["username"], body["password"]) is None
    assert _qs.verify_student_login(body["username"], payload["password"])
    assert _qs.verify_student_login(body["username"].lower(), payload["password"])

    # 重置不改学生关联、不改账号数量
    with _db.Session(world["engine"]) as sess:
        acct = sess.query(_qs.StudentAccount).filter_by(student_id=sid).one()
        assert acct.username == body["username"] and int(acct.is_active) == 1
    assert front.get(f"/api/booking/{bid}/handoff").get_json()["booking"]["student_id"] == sid

    # 尚无账号时重置给出明确错误而不是静默 200
    other, _, _ = seed(world["engine"], "未开户学生", at(today, 11), world["sh"])
    before = front.post(f"/api/booking/{other}/handoff/reset")
    assert before.status_code == 400 and before.get_json()["error"] == "该学生尚无账号"

    # 前台对他人办公室/非当日预约的账号写操作一律拒绝且不落库
    adv_client = world["app"].test_client()
    login(adv_client, world["adv_sh"], "advisor", "李顾问", "李顾问", world["sh"], scope="own")
    other_office, _, _ = seed(world["engine"], "北京学生", at(today, 12), world["bj"])
    denied = front.post(f"/api/booking/{other_office}/handoff/account")
    assert denied.status_code == 403
    assert world["app"].test_client().post(
        f"/api/booking/{other_office}/handoff/account").status_code == 401
    with _db.Session(world["engine"]) as sess:
        assert sess.query(_qs.StudentAccount).filter_by(
            student_id=sess.query(_db.Booking.student_id).filter_by(
                id=other_office).scalar()).count() == 0


def test_account_write_roles_and_method_surface(world):
    """账号写接口的角色矩阵与显式 OPTIONS；拒绝路径不落库。"""
    today = date.today()
    bid, _, _ = seed(world["engine"], "角色矩阵", at(today, 10), world["sh"])

    admin = world["app"].test_client()
    login(admin, world["admin"], "admin", "总管")
    options = admin.options(f"/api/booking/{bid}/handoff/account")
    assert options.status_code == 200
    assert set(options.headers["Allow"].replace(" ", "").split(",")) == {"POST", "OPTIONS"}
    assert admin.get(f"/api/booking/{bid}/handoff/account").status_code == 405

    viewer = world["app"].test_client()
    login(viewer, world["viewer"], "viewer", "只读", scope="all")
    assert viewer.get(f"/api/booking/{bid}/handoff").status_code == 403
    assert viewer.post(f"/api/booking/{bid}/handoff/account").status_code == 403
    assert viewer.post(f"/api/booking/{bid}/handoff/reset").status_code == 403
    with _db.Session(world["engine"]) as sess:
        assert sess.execute(func.count(_qs.StudentAccount.id)).scalar() == 0
