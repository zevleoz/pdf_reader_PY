"""Task C 验收：内部预约来源、账号交接、测评师分配、前台隔离。"""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from flask import Flask

import app_utils
import db as _db
import questionnaire_store as _qs
from blueprints import tools as tools_bp
from blueprints import workspace as workspace_bp


@pytest.fixture()
def world(tmp_path, monkeypatch):
    engine = _db.create_engine(
        f"sqlite:///{tmp_path/'task_c.db'}", connect_args={"check_same_thread": False})
    _db.Base.metadata.create_all(engine)
    monkeypatch.setattr(_db, "engine", engine)
    monkeypatch.setattr(_qs, "engine", engine)
    monkeypatch.setattr(app_utils, "_SESSION_USER_CACHE", {})
    _db.ensure_locations()
    locs = {l["name"]: l["id"] for l in _db.list_locations()}
    sh = locs.get("上海") or next(iter(locs.values()))
    bj = locs.get("北京") or next(v for k, v in locs.items() if v != sh)

    admin = _db.create_user("admin", "pw", "admin", display_name="总管",
                            is_assessor=1, office_id=sh)
    advisor = _db.create_user("advisor1", "pw", "advisor", display_name="李顾问",
                              advisor_name="李顾问", office_id=sh)
    a_sh = _db.create_user("a_sh", "pw", "advisor", display_name="张测评",
                           advisor_name="张测评", is_assessor=1, office_id=sh)
    a_bj = _db.create_user("a_bj", "pw", "advisor", display_name="王测评",
                           advisor_name="王测评", is_assessor=1, office_id=bj)
    front_sh = _db.create_user("front_sh", "pw", "front", display_name="前台小周",
                               office_id=sh)
    front_bj = _db.create_user("front_bj", "pw", "front", display_name="前台小王",
                               office_id=bj)

    app = Flask(__name__)
    app.secret_key = "test-secret"
    app.register_blueprint(tools_bp.bp)
    app.register_blueprint(workspace_bp.bp)
    app_utils.register_front_desk_guard(app)
    return {
        "app": app, "engine": engine, "sh": sh, "bj": bj,
        "admin": admin, "advisor": advisor, "a_sh": a_sh, "a_bj": a_bj,
        "front_sh": front_sh, "front_bj": front_bj,
    }


def login(client, user_id, role, name, advisor_name="", office_id=None):
    client.environ_base["HTTP_X_CSRF_TOKEN"] = "appointment-test-token"
    with client.session_transaction() as sess:
        sess["_csrf_token"] = "appointment-test-token"
        sess["user_id"] = user_id
        sess["username"] = name
        sess["role"] = role
        sess["display_name"] = name
        sess["advisor_name"] = advisor_name
        sess["student_scope"] = "none" if role == "front" else "all"
        sess["detail_level"] = "full"
        sess["m1_access"] = 0
        sess["m1_admin"] = 0
        if office_id is not None:
            sess["office_id"] = office_id


def tomorrow(slot="10:00"):
    d = date.today() + timedelta(days=1)
    return d, slot


def staff_booking(client, loc, name, slot="10:00", source="internal", requester="王顾问",
                  day=None):
    d, slot = tomorrow(slot)
    return client.post("/api/bookings/staff", json={
        "location_id": loc, "new_name": name, "source": source,
        "requester_name": requester,
        "appointment_time": f"{(day or d).isoformat()}T{slot}:00",
    })


def test_staff_booking_source_and_account_handoff_idempotent(world):
    client = world["app"].test_client()
    login(client, world["admin"], "admin", "总管")
    r = staff_booking(client, world["sh"], "陈同学", source="referral")
    assert r.status_code == 200, r.get_json()
    bid = r.get_json()["booking_id"]

    h = client.get(f"/api/booking/{bid}/handoff").get_json()["booking"]
    assert h["source"] == "referral" and h["source_label"] == "顾问预约"
    assert h["requester_name"] == "王顾问"
    assert h["account"]["exists"] is False

    first = client.post(f"/api/booking/{bid}/handoff/account").get_json()
    second = client.post(f"/api/booking/{bid}/handoff/account").get_json()
    assert first["created"] is True and first["password"]
    assert second["created"] is False and second["password"] is None
    assert first["username"] == second["username"]
    assert first["student_id"] == second["student_id"] == h["student_id"]
    with _db.Session(world["engine"]) as sess:
        assert sess.query(_qs.StudentAccount).filter_by(
            student_id=h["student_id"]).count() == 1


def test_two_offices_same_name_students_get_distinct_accounts(world):
    client = world["app"].test_client()
    login(client, world["admin"], "admin", "总管")
    r1 = staff_booking(client, world["sh"], "同名学生")
    r2 = staff_booking(client, world["bj"], "同名学生", slot="11:00")
    assert r1.status_code == 200 and r2.status_code == 200
    b1, b2 = r1.get_json()["booking_id"], r2.get_json()["booking_id"]
    h1 = client.get(f"/api/booking/{b1}/handoff").get_json()["booking"]
    h2 = client.get(f"/api/booking/{b2}/handoff").get_json()["booking"]
    assert h1["student_id"] != h2["student_id"]
    assert h1["student_code"] != h2["student_code"]
    a1 = client.post(f"/api/booking/{b1}/handoff/account").get_json()
    a2 = client.post(f"/api/booking/{b2}/handoff/account").get_json()
    assert a1["username"] != a2["username"]


def test_assign_validates_office_availability_and_conflict(world):
    client = world["app"].test_client()
    login(client, world["admin"], "admin", "总管")
    d, slot = tomorrow("10:00")
    b1 = staff_booking(client, world["sh"], "甲同学").get_json()["booking_id"]
    b2 = staff_booking(client, world["sh"], "乙同学").get_json()["booking_id"]

    cands = client.get(f"/api/booking/{b1}/assessor-candidates").get_json()["candidates"]
    ids = {c["id"] for c in cands}
    assert world["a_sh"] in ids and world["admin"] in ids
    assert world["a_bj"] not in ids

    # 跨办公室拒绝
    bad = client.post(f"/api/booking/{b1}/assign", json={"assessor_id": world["a_bj"]})
    assert bad.status_code == 400 and "办公室" in bad.get_json()["error"]

    # 关闭时段后不可分配
    _db.set_assessor_availability(world["a_sh"], world["sh"], d,
                                  [{"time_slot": slot, "is_available": False}])
    closed = client.post(f"/api/booking/{b1}/assign", json={"assessor_id": world["a_sh"]})
    assert closed.status_code == 400 and "不可约" in closed.get_json()["error"]

    # 正常分配后再把同一测评师分给同一时段的另一预约 → 冲突
    _db.set_assessor_availability(world["a_sh"], world["sh"], d,
                                  [{"time_slot": slot, "is_available": True}])
    ok = client.post(f"/api/booking/{b1}/assign", json={"assessor_id": world["a_sh"]})
    assert ok.status_code == 200
    conflict = client.post(f"/api/booking/{b2}/assign", json={"assessor_id": world["a_sh"]})
    assert conflict.status_code == 409 and "已有" in conflict.get_json()["error"]
    left = client.get(f"/api/booking/{b2}/assessor-candidates").get_json()["candidates"]
    assert world["a_sh"] not in {c["id"] for c in left}


def test_front_desk_only_today_office_and_no_backend_access(world, monkeypatch):
    monkeypatch.setattr(tools_bp, "_booking_now", lambda: datetime.combine(date.today() - timedelta(days=1), time(8)))
    admin_client = world["app"].test_client()
    login(admin_client, world["admin"], "admin", "总管")
    today = date.today()
    r1 = staff_booking(admin_client, world["sh"], "今日学生", day=today)
    r2 = staff_booking(admin_client, world["bj"], "北京学生", day=today)
    b1 = r1.get_json()["booking_id"]
    b2 = r2.get_json()["booking_id"]
    monkeypatch.setattr(tools_bp, "_booking_now", lambda: datetime.combine(today, time(8)))
    code1 = admin_client.get(f"/api/booking/{b1}/handoff").get_json()["booking"]["student_code"]

    front = world["app"].test_client()
    login(front, world["front_sh"], "front", "前台小周", office_id=world["sh"])
    listed = front.get("/api/handoff/bookings").get_json()["bookings"]
    assert {b["id"] for b in listed} == {b1}
    assert front.get(f"/api/booking/{b1}/handoff").status_code == 200
    assert front.get(f"/api/booking/{b2}/handoff").status_code == 403
    assert front.post(f"/api/booking/{b1}/handoff/account").status_code == 200

    # 直达后台接口全部拒绝
    assert front.get(f"/api/profiling/students/{code1}").status_code == 403
    assert front.get(f"/api/students/{code1}/y4").status_code == 403
    assert front.get(f"/students/{code1}/api/y4/build/file").status_code == 403
    assert front.get(f"/api/bookings/week?loc={world['sh']}").status_code == 403
    assert front.get(f"/api/students").status_code == 403

    # 非当日预约也不能处理
    fut = date.today() + timedelta(days=2)
    future = staff_booking(admin_client, world["sh"], "未来学生", day=fut).get_json()["booking_id"]
    assert front.get(f"/api/booking/{future}/handoff").status_code == 403


def test_front_can_login_and_logout_through_guard(world):
    from blueprints import auth as auth_bp
    from blueprints import m1 as m1_bp

    app = Flask(__name__)
    app.secret_key = "test-secret"
    app.register_blueprint(auth_bp.bp)
    app.register_blueprint(m1_bp.bp)
    app.register_blueprint(tools_bp.bp)
    app_utils.register_front_desk_guard(app)
    client = app.test_client()
    login(client, world["front_sh"], "front", "前台小周", office_id=world["sh"])

    r = client.post("/api/admin/login", json={"username": "front_sh", "password": "pw"})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["role"] == "front"
    landing = client.get("/platforms")
    assert landing.status_code == 302 and landing.headers["Location"] == "/app/handoff"
    assert client.get("/m1/assets/login_crest_white.png").status_code == 200
    assert client.get("/m1").status_code == 403
    # 已登录前台仍可打开交接列表，也能正常退出
    assert client.get("/api/handoff/bookings").status_code == 200
    assert client.post("/api/admin/logout").status_code == 200
    assert client.get("/api/handoff/bookings").status_code == 401


def test_parent_invite_is_single_use_and_keeps_staff_attribution(world):
    client = world["app"].test_client()
    login(client, world["advisor"], "advisor", "李顾问", "李顾问")
    inv = client.post("/api/bookings/invite",
                      json={"location_id": world["sh"], "source": "referral"}).get_json()
    assert inv["ok"] and "/booking?invite=" in inv["url"]
    d, slot = tomorrow("10:00")
    payload = {"location_id": world["sh"], "student_name": "邀请学生",
               "appointment_time": f"{d.isoformat()}T{slot}:00",
               "invite": inv["invite_token"]}
    pub = world["app"].test_client()
    r = pub.post("/api/booking", json=payload)
    assert r.status_code == 200, r.get_json()
    h = client.get(f"/api/booking/{r.get_json()['booking_id']}/handoff").get_json()["booking"]
    assert h["source"] == "referral"
    assert h["created_by"] == world["advisor"]
    assert h["requester_name"] == "李顾问"
    again = pub.post("/api/booking", json={**payload, "appointment_time":
                                           f"{tomorrow('11:00')[0].isoformat()}T11:00:00"})
    assert again.status_code == 409


def test_assessor_availability_is_self_service_only(world):
    client = world["app"].test_client()
    login(client, world["a_sh"], "advisor", "张测评", "张测评")
    d, slot = tomorrow("13:00")
    r = client.post("/api/assessor/availability", json={
        "date": d.isoformat(),
        "slots": [{"time_slot": slot, "is_available": False}],
    })
    assert r.status_code == 200
    got = client.get(f"/api/assessor/availability?start={d.isoformat()}&days=1").get_json()
    assert got["availability"][d.isoformat()][slot] is False

    non_assessor = world["app"].test_client()
    login(non_assessor, world["advisor"], "advisor", "李顾问", "李顾问")
    assert non_assessor.get("/api/assessor/availability").status_code == 403


def test_profile_schedule_exposes_assignment(world):
    client = world["app"].test_client()
    login(client, world["admin"], "admin", "总管")
    bid = staff_booking(client, world["sh"], "档案学生").get_json()["booking_id"]
    code = client.get(f"/api/booking/{bid}/handoff").get_json()["booking"]["student_code"]
    client.post(f"/api/booking/{bid}/assign", json={"assessor_id": world["a_sh"]})
    body = client.get(f"/api/profiling/students/{code}/schedule").get_json()
    assert body["ok"] and body["can_assign"] is True
    row = body["bookings"][0]
    assert row["assessor_id"] == world["a_sh"]
    assert row["assessor_name"] == "张测评"
    assert row["source"] == "internal"


def test_role_change_to_front_applies_before_backend_route(world):
    from blueprints import students as students_bp

    app = world["app"]
    app.register_blueprint(students_bp.bp)
    client = app.test_client()
    login(client, world["advisor"], "advisor", "李顾问", advisor_name="李顾问")
    assert client.get("/students/absent/api/y4/build/file").status_code == 404
    _db.update_user(world["advisor"], role="front", office_id=world["sh"])
    app_utils.invalidate_session_user(world["advisor"])
    assert client.get("/students/absent/api/y4/build/file").status_code == 403


def test_staff_retry_reuses_booking_and_student_across_sessions(world):
    request_id = str(uuid4())
    d, slot = tomorrow()
    start = Barrier(2)

    def submit(_):
        client = world["app"].test_client()
        login(client, world["advisor"], "advisor", "李顾问", advisor_name="李顾问")
        start.wait(timeout=10)
        return client.post("/api/bookings/staff", json={
            "location_id": world["sh"], "new_name": "重复确认测试",
            "appointment_time": f"{d.isoformat()}T{slot}:00", "request_id": request_id,
        })

    with ThreadPoolExecutor(max_workers=2) as pool:
        first, second = pool.map(submit, range(2))
    assert first.status_code == second.status_code == 200
    assert first.get_json() == second.get_json()
    with _db.Session(world["engine"]) as sess:
        assert sess.query(_db.Booking).filter_by(staff_request_id=request_id).count() == 1
        assert sess.query(_db.Student).filter_by(name="重复确认测试").count() == 1


def test_same_second_invites_are_distinct_and_concurrent_redemption_is_single_use(world):
    owner = world["app"].test_client()
    login(owner, world["advisor"], "advisor", "李顾问", advisor_name="李顾问")
    payload = {"location_id": world["sh"], "source": "referral"}
    first = owner.post("/api/bookings/invite", json=payload).get_json()["invite_token"]
    second = owner.post("/api/bookings/invite", json=payload).get_json()["invite_token"]
    assert first != second
    d, _ = tomorrow()
    start = Barrier(2)

    def redeem(slot):
        client = world["app"].test_client()
        start.wait(timeout=10)
        return client.post("/api/booking", json={
            "location_id": world["sh"], "student_name": "一次性邀请测试",
            "appointment_time": f"{d.isoformat()}T{slot}:00", "invite": first,
        })

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(redeem, ("10:00", "11:00")))
    assert sorted(r.status_code for r in responses) == [200, 409]
    with _db.Session(world["engine"]) as sess:
        assert sess.query(_db.Booking).filter_by(invite_token=first).count() == 1
        assert sess.query(_db.Student).filter_by(name="一次性邀请测试").count() == 1


def test_concurrent_account_handoff_reuses_existing_account(world, monkeypatch):
    admin = world["app"].test_client()
    login(admin, world["admin"], "admin", "总管")
    booking = staff_booking(admin, world["sh"], "并发账号向导").get_json()["booking_id"]
    original_hash = _qs.generate_password_hash
    before_insert = Barrier(2)

    def synchronized_hash(password):
        before_insert.wait(timeout=10)
        return original_hash(password)

    monkeypatch.setattr(_qs, "generate_password_hash", synchronized_hash)

    def issue(_):
        client = world["app"].test_client()
        login(client, world["admin"], "admin", "总管")
        return client.post(f"/api/booking/{booking}/handoff/account")

    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(issue, range(2)))
    assert [r.status_code for r in responses] == [200, 200]
    accounts = [r.get_json() for r in responses]
    assert len({(a["student_id"], a["username"]) for a in accounts}) == 1
    assert sum(a["created"] for a in accounts) == sum(bool(a["password"]) for a in accounts) == 1


def test_front_staff_create_scopes_dates_and_minimal_receipt(world, monkeypatch):
    app = world["app"]
    now = datetime(2026, 11, 30, 9, 40)
    monkeypatch.setattr(tools_bp, "_booking_now", lambda: now)
    front = app.test_client()
    login(front, world["front_sh"], "front", "前台小周")
    base = "/api/bookings/staff"
    options = front.get(base + "/options").json
    assert options["locations"] == [{"id": world["sh"], "name": "上海"}]
    assert front.get(base + "/options?date=2026-11-30").status_code == 400
    slots = front.get(base + "/options?date=2026-12-01").json["slots"]
    assert next(slot for slot in slots if slot["time_slot"] == "09:30")["is_available"]

    body = {"new_name": "前台虚构学生", "appointment_time": "2026-12-01T13:00",
            "request_id": str(uuid4()), "requester_name": "伪造经办人"}
    assert front.post(base, json=body, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    assert front.post(base, json={**body, "location_id": world["bj"]}).status_code == 403
    assert front.post(base, json={**body, "student_code": "Y4-0001"}).status_code == 403
    assert front.post(base, json={**body, "appointment_time": "2026-11-30T09:30"}).status_code == 400
    result = front.post(base, json=body)
    assert result.status_code == 200
    bid = result.json["booking_id"]
    assert set(result.json["booking"]) == {
        "student_name", "appointment_date", "appointment_slot", "location_name", "status",
    }
    assert front.post(base, json=body).json == result.json
    assert front.post(base, json={**body, "appointment_time": "2026-12-01T13:30"}).status_code == 409
    assert _db.get_booking_detail(bid)["requester_name"] == "前台小周"
    assert front.get(f"/api/booking/{bid}/handoff").status_code == 403
    assert front.post(f"/api/booking/{bid}/cancel").status_code == 403

    future = front.post(base, json={**body, "request_id": str(uuid4()),
                                    "appointment_time": "2026-12-02T13:00"})
    assert future.status_code == 200
    assert front.get(f"/api/booking/{future.json['booking_id']}/handoff").status_code == 403
    _db.update_user(world["front_sh"], office_ids=[world["sh"], world["bj"]])
    assert front.post(base, json=body).status_code == 400
    assert len(front.get(base + "/options").json["locations"]) == 2


def test_booking_cancel_and_remove_apply_role_scope_and_retry_rules(world, monkeypatch):
    app = world["app"]
    monkeypatch.setattr(tools_bp, "_booking_now", lambda: datetime(2026, 11, 30, 8))
    front, advisor, admin = [app.test_client() for _ in range(3)]
    login(front, world["front_sh"], "front", "前台小周")
    login(advisor, world["advisor"], "advisor", "李顾问", advisor_name="李顾问")
    login(admin, world["admin"], "admin", "总管")
    body = {"new_name": "导师虚构学生", "appointment_time": "2026-12-01T13:00",
            "request_id": str(uuid4())}
    booking_id = advisor.post("/api/bookings/staff", json=body).json["booking_id"]
    other = admin.post("/api/bookings/staff", json={**body, "new_name": "另一位学生"}).json["booking_id"]
    student_id = _db.get_booking_detail(booking_id)["student_id"]
    url = f"/api/booking/{booking_id}"
    assert advisor.post(f"/api/booking/{other}/cancel").status_code == 403
    assert admin.delete(url).status_code == 409
    assert front.delete(url).status_code == 403
    assert advisor.delete(url).status_code == 403
    assert advisor.post(url + "/cancel").status_code == 200
    assert advisor.post(url + "/cancel").status_code == 200
    assert admin.post(url + "/complete").status_code == 409
    assert _db.get_slot_booking_counts(date(2026, 12, 1), world["sh"])["13:00"] == 1
    history = "/api/bookings/cancelled?start=2026-11-30"
    assert [row["id"] for row in admin.get(history).json["bookings"]] == [booking_id]
    assert advisor.get(history).status_code == 403
    assert admin.delete(url).status_code == 200
    assert admin.delete(url).status_code == 200
    assert _db.get_student(student_id)
    assert advisor.post("/api/bookings/staff", json=body).status_code == 409
    assert admin.get(history).json["bookings"] == []


def test_parent_and_front_share_the_last_place_without_creating_a_stray_student(world, monkeypatch):
    day = date(2026, 12, 1)
    slot = datetime.combine(day, time(13))
    monkeypatch.setattr(tools_bp, "_booking_now", lambda: datetime(2026, 11, 30, 8))
    for seat in range(_db.SLOT_CAPACITY - 1):
        _db.add_booking(f"已占座位 {seat}", slot, location_id=world["sh"], capacity=_db.SLOT_CAPACITY)
    app = world["app"]
    barrier = Barrier(2)

    def parent():
        client = app.test_client()
        barrier.wait(timeout=10)
        return client.post("/api/booking", json={"student_name": "家长虚构学生",
                                               "appointment_time": slot.isoformat(),
                                               "location_id": world["sh"]})

    def reception():
        client = app.test_client()
        login(client, world["front_sh"], "front", "前台小周")
        barrier.wait(timeout=10)
        return client.post("/api/bookings/staff", json={"new_name": "前台虚构学生",
                                                       "appointment_time": slot.isoformat()})

    with ThreadPoolExecutor(max_workers=2) as pool:
        requests = pool.submit(parent), pool.submit(reception)
        assert sorted(response.result(timeout=15).status_code for response in requests) == [200, 409]
    with _db.Session(world["engine"]) as session:
        assert session.query(_db.Student).count() == 1
    assert _db.get_slot_booking_counts(day, world["sh"])["13:00"] == _db.SLOT_CAPACITY


def test_shared_booking_link_keeps_family_invitations_and_legacy_staff_bookmarks(world):
    from blueprints import app_shell, auth

    app = world["app"]
    app.register_blueprint(app_shell.bp)
    app.register_blueprint(auth.bp)
    anonymous = app.test_client()
    family = anonymous.get("/booking")
    assert b'id="fAdvisor"' in family.data
    assert b'id="fConsent"' not in family.data
    assert b'/login?next=' not in family.data
    assert anonymous.get("/booking?staff=1").status_code == 200
    assert anonymous.get("/booking?mine=1").status_code == 302
    assert "no-store" in family.headers["Cache-Control"]
    legacy = anonymous.get("/app/booking/new?from=student&student=Y4-0001")
    assert legacy.location == "/booking?from=student&student=Y4-0001"
    assert anonymous.get(legacy.location).status_code == 200

    front = app.test_client()
    login(front, world["front_sh"], "front", "前台小周")
    staff = front.get("/booking")
    assert b'id="fAdvisor"' in staff.data
    assert b'/booking?mine=1' in staff.data
    assert b'/static/booking.css' in staff.data
    assert "no-store" in staff.headers["Cache-Control"]
    assert front.get("/app/booking/new?loc=1").location == "/booking?loc=1"
    for url in ("/booking?family=1&loc=1", "/booking?invite=example&loc=1"):
        forced_family = front.get(url)
        assert b'id="fAdvisor"' in forced_family.data
        assert b'/booking?mine=1' not in forced_family.data
    assert front.post("/api/booking", json={}).status_code == 403

    viewer = app.test_client()
    user = _db.create_user("readonly", "test-password", "viewer")
    login(viewer, user, "viewer", "只读")
    assert b'id="fAdvisor"' in viewer.get("/booking").data
    assert viewer.get("/booking?staff=1").status_code == 200
    assert viewer.get("/booking?mine=1").status_code == 403


def test_staff_can_list_reschedule_and_cancel_only_their_reservations(world, monkeypatch):
    monkeypatch.setattr(tools_bp, "_booking_now", lambda: datetime(2026, 11, 30, 8))
    notifications = []
    monkeypatch.setattr(tools_bp.feishu_notify, "notify_booking",
                        lambda booking_id, event: notifications.append((booking_id, event)))
    app = world["app"]
    owner, stranger, admin, family = [app.test_client() for _ in range(4)]
    login(owner, world["front_sh"], "front", "前台小周")
    login(stranger, world["front_bj"], "front", "前台小王")
    login(admin, world["admin"], "admin", "总管")
    body = {"new_name": "我的虚构学生", "location_id": world["sh"], "appointment_time": "2026-12-01T13:00",
            "school": "虚构学校", "notes": "原备注"}
    assert family.post("/api/booking", json={"student_name": "同日家长", "appointment_time": "2026-11-30T13:00"}).status_code == 400
    for client in (owner, admin):
        assert client.post("/api/bookings/staff", json={
            **body, "appointment_time": "2026-11-30T13:00",
        }).status_code == 400
    response = owner.post("/api/bookings/staff", json=body)
    assert response.status_code == 200
    booking_id = response.json["booking_id"]
    assert b"/booking?edit=" in owner.get("/booking?mine=1").data
    assert b"/booking?edit=" not in stranger.get("/booking?mine=1").data
    assert stranger.get(f"/booking?edit={booking_id}").status_code == 404
    assert owner.get(f"/booking?edit={booking_id}").status_code == 200

    path = f"/api/bookings/staff/{booking_id}"
    update = {"location_id": world["sh"], "appointment_time": "2026-12-01T14:00:00",
              "notes": "更新备注", "original": [world["sh"], "2026-12-01T13:00:00", "原备注"]}
    assert admin.patch(path, json=update).status_code == 404
    assert stranger.post(path).status_code == 404
    assert owner.patch(path, json={**update, "location_id": world["bj"]}).status_code == 403
    assert owner.patch(path, json={**update, "appointment_time": "2026-11-30T14:00:00"}).status_code == 400
    assert owner.patch(path, json=update, headers={"X-CSRF-Token": "wrong"}).status_code == 403
    _db.batch_set_availability(date(2026, 12, 1), [{"time_slot": "14:00", "is_available": False}], world["sh"])
    assert owner.patch(path, json=update).status_code == 409
    assert _db.get_booking_detail(booking_id)["appointment_slot"] == "13:00"
    _db.batch_set_availability(date(2026, 12, 1), [{"time_slot": "14:00", "is_available": True}], world["sh"])
    assert owner.patch(path, json=update).status_code == 200
    assert owner.patch(path, json=update).status_code == 200
    assert owner.patch(path, json={**update, "appointment_time": "2026-12-01T14:30:00"}).status_code == 409
    record = _db.staff_bookings(world["front_sh"])[0]
    assert record["school"] == "虚构学校" and record["notes"] == "更新备注"
    assert record["appointment_time"].strftime("%H:%M") == "14:00"
    assert _db.get_slot_booking_counts(date(2026, 12, 1), world["sh"]).get("13:00", 0) == 0
    assert owner.post(path).status_code == 200
    assert owner.post(path).status_code == 200
    assert _db.staff_bookings(world["front_sh"])[0]["status"] == "cancelled"
    assert notifications == [(booking_id, "created"), (booking_id, "cancelled")]

    parent_booking = family.post("/api/booking", json={
        "student_name": "虚构家长学员", "appointment_time": "2026-12-01T15:00",
    }).json["booking_id"]
    complete = f"/api/booking/{parent_booking}/complete"
    first = admin.post(complete)
    assert first.status_code == 200
    assert admin.post(complete).json == first.json
    assert notifications[-2:] == [(parent_booking, "created"), (parent_booking, "completed")]


def test_no_login_intake_records_the_entered_advisor_without_granting_account_access(world, monkeypatch):
    monkeypatch.setattr(tools_bp, "_booking_now", lambda: datetime(2026, 11, 30, 8))
    events = []
    monkeypatch.setattr(tools_bp.feishu_notify, "notify_booking", lambda booking_id, event: events.append((booking_id, event)))
    anonymous = world["app"].test_client()
    endpoint = "/api/booking/intake"
    form = {"student_name": "虚构学员", "student_nickname": " Alex ",
            "parent_name": " 虚构家长 ", "parent_phone": "138 0000 0000", "location_id": world["sh"],
            "appointment_time": "2026-12-01T13:00:00", "advisor_name": " 李顾问 ",
            "single_parent": True, "notes": "虚构测评备注", "chinese_at_native_level": True}
    assert anonymous.post(endpoint, json={**form, "advisor_name": " "}).status_code == 400
    assert anonymous.post(endpoint, json={**form, "location_id": None}).status_code == 400
    assert anonymous.post(endpoint, json={**form, "appointment_time": "2026-11-30T13:00:00"}).status_code == 400
    for invalid in ({"student_name": " "}, {"parent_name": ""}, {"parent_phone": "+123@example.test"},
                    {"chinese_at_native_level": "false"}):
        assert anonymous.post(endpoint, json={**form, **invalid}).status_code == 400
    response = anonymous.post(endpoint, json=form)
    assert response.status_code == 200
    booking_id = response.json["booking_id"]
    booking = _db.get_booking_detail(booking_id)
    assert booking["advisor_name"] == booking["requester_name"] == "李顾问"
    assert (booking["student_name"], booking["student_nickname"], booking["parent_name"], booking["parent_phone"]) == (
        "虚构学员", "Alex", "虚构家长", "+8613800000000",
    )
    assert booking["chinese_at_native_level"] is True
    assert booking["understands_basic_chinese"] is None
    assert "parent_phone" not in response.json
    assert anonymous.get(f"/api/booking/{booking_id}/handoff").status_code == 401
    assert booking["source"] == "internal" and booking["created_by"] is None
    student = _db.get_student(response.json["student_id"])
    assert student["advisor_name"] == "李顾问"
    assert _db.get_student_by_code(student["student_code"])["single_parent"] == "true"
    saved = _db.get_bookings()[0]
    assert saved["single_parent"] == "true" and saved["notes"] == "虚构测评备注"
    assert events == [(booking_id, "created")]
    assert anonymous.post(f"/api/bookings/staff/{booking_id}").status_code == 401
    assert _db.staff_bookings(world["advisor"]) == []


def test_booking_receipt_signup_uses_unique_email_or_phone_with_booking_only_access(world, monkeypatch):
    from blueprints import app_shell, auth

    app = world["app"]
    app.register_blueprint(app_shell.bp)
    app.register_blueprint(auth.bp)
    monkeypatch.delenv("BOOKING_COMPANY_EMAIL_DOMAINS", raising=False)
    monkeypatch.setattr(tools_bp, "_booking_now", lambda: datetime(2026, 11, 30, 8))
    contact = {"parent_name": "演示家长", "parent_phone": "139 0000 0000"}
    person = app.test_client()
    response = person.post("/api/booking/intake", json={
        **contact, "student_name": "首次虚构学生", "advisor_name": "虚构同事", "location_id": world["sh"],
        "appointment_time": "2026-12-01T13:00:00",
    })
    assert response.status_code == 200
    receipt = response.json["registration_token"]
    first_booking = response.json["booking_id"]
    finish_path = "/api/booking/signup"
    password = "my test booking password"
    signup = {"receipt": receipt, "identifier": "Demo@APP-ARK.COM", "password": password}
    for rejected in ("demo@other.test", "demo@app-ark.com.other.test", "demo@sub.app-ark.com", "123"):
        assert person.post(finish_path, json={**signup, "identifier": rejected}).status_code == 400
    assert person.post(finish_path, json={**signup, "receipt": "forged"}).status_code == 400
    assert person.post(finish_path, json=signup).status_code == 200

    user = _db.verify_user("demo@app-ark.com", password)
    assert (user["role"], user["student_scope"], user["detail_level"], user["m1_access"]) == (
        "booking", "none", "summary", 0,
    )
    assert [row["id"] for row in _db.staff_bookings(user["id"])] == [first_booking]
    assert "首次虚构学生" in person.get("/booking?mine=1").get_data(as_text=True)
    assert person.get("/booking?mine=1").status_code == 200
    assert person.get("/platforms").location == "/booking?mine=1"
    for path in ("/app/workbench", "/app/handoff", "/tools/bookings", "/api/app/boot",
                 "/api/handoff/bookings", "/api/bookings/week", "/api/students/search",
                 "/api/profiling/students"):
        assert person.get(path).status_code == 403, path
    assert person.post("/api/bookings/staff", json={
        "student_code": "Y4-0001", "location_id": world["sh"], "appointment_time": "2026-12-01T15:30:00",
    }, headers={"X-CSRF-Token": app_utils_token(person)}).status_code == 403
    again = person.post("/api/bookings/staff", json={
        **contact, "chinese_at_native_level": False, "new_name": "后续虚构学生", "advisor_name": "虚构同事", "location_id": world["sh"],
        "appointment_time": "2026-12-01T15:30:00",
    }, headers={"X-CSRF-Token": app_utils_token(person)})
    assert again.status_code == 200
    again_details = _db.get_booking_detail(again.json["booking_id"])
    assert again_details["student_nickname"] == ""
    assert again_details["chinese_at_native_level"] is False
    assert _db.get_booking_detail(first_booking)["chinese_at_native_level"] is None
    assert again_details["parent_phone"] == "+8613900000000"
    edit_page = person.get(f'/booking?edit={again.json["booking_id"]}').get_data(as_text=True)
    assert 'value="+8613900000000"' in edit_page
    another = app.test_client()
    assert another.post(finish_path, json=signup).status_code == 409
    assert another.post("/api/admin/login", json={"username": "DEMO@APP-ARK.COM", "password": password}).status_code == 200
    assert "后续虚构学生" in another.get("/booking?mine=1").get_data(as_text=True)
    assert another.post(f"/api/bookings/staff/{first_booking}",
                        headers={"X-CSRF-Token": app_utils_token(another)}).status_code == 200
    assert _db.get_booking_detail(first_booking)["status"] == "cancelled"

    phone_user = app.test_client()
    phone_booking = phone_user.post("/api/booking/intake", json={
        **contact, "student_name": "手机号预约", "advisor_name": "另一位虚构同事", "location_id": world["sh"],
        "appointment_time": "2026-12-01T14:30:00",
    }).json
    phone_signup = {**signup, "receipt": phone_booking["registration_token"], "identifier": "138 0000 0000"}
    assert phone_user.post(finish_path, json=phone_signup).status_code == 200
    phone_account = _db.verify_user("+8613800000000", password)
    assert [row["id"] for row in _db.staff_bookings(phone_account["id"])] == [phone_booking["booking_id"]]
    assert "首次虚构学生" not in phone_user.get("/booking?mine=1").get_data(as_text=True)
    assert phone_user.post("/api/admin/logout").status_code == 200
    assert phone_user.post("/api/admin/login", json={"username": "13800000000", "password": password}).status_code == 200

    duplicate = app.test_client()
    unclaimed = duplicate.post("/api/booking/intake", json={
        **contact, "student_name": "待认领预约", "advisor_name": "另一位虚构同事", "location_id": world["sh"],
        "appointment_time": "2026-12-01T14:30:00",
    }).json
    assert duplicate.post(finish_path, json={
        **phone_signup, "identifier": "+86 138-0000-0000", "receipt": unclaimed["registration_token"],
    }).status_code == 409
    assert _db.get_booking_detail(unclaimed["booking_id"])["created_by"] is None


def app_utils_token(client):
    with client.session_transaction() as session:
        return session.get("_csrf_token", "")
