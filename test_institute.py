"""Institute integration tests use isolated SQLite and synthetic staff accounts."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import pytest

import app_utils
import db
import institute
import partner_reservations


@pytest.fixture()
def site(tmp_path, monkeypatch):
    from scripts.maitian_samples import samples
    monkeypatch.setenv("Y4_TRAINING_DIR", samples(tmp_path))
    url = f"sqlite:///{tmp_path}/institute.db"
    engine = db.create_engine(url)
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "DATABASE_URL", url)
    monkeypatch.setattr(app_utils, "_SESSION_USER_CACHE", {})
    monkeypatch.setattr(app_utils, "_RATE_BUCKETS", {})
    import app
    server = app.create_app()
    server.config.update(TESTING=True, SECRET_KEY="test")
    db.create_user("owner", "test", "admin")
    yield server
    engine.dispose()


def login(site, username, *, trained=False):
    if trained:
        from staff_learning import LearningAccess
        with db.Session(db.engine) as s:
            uid = db.get_user_by_username(username)["id"]
            s.add(LearningAccess(uid=uid, enrolled=datetime.utcnow(), quiz=datetime.utcnow()))
            s.commit()
    client = site.test_client()
    assert client.post("/api/admin/login", json=dict(username=username, password="test")).status_code == 200
    with client.session_transaction() as session:
        session["_csrf_token"] = "test"
    client.environ_base["HTTP_X_CSRF_TOKEN"] = "test"
    return client


def slot(n=1, time="10:00"):
    return f"{db.booking_today() + timedelta(days=n)}|{time}"


def plan(office, *slots, days=7, revision=0):
    return dict(office_id=office, today=db.booking_today().isoformat(),
                days=days, revision=revision, availability=list(slots))


URL = "/api/institute/calendar"


def test_level_routing_and_access(site):
    admin = login(site, "owner")
    assert admin.get("/api/app/boot").json["user"]["role_label"] == "L3"
    new = admin.post("/api/users", json=dict(username="team", password="test", role="L2")).json
    assistant = login(site, "team")
    assert assistant.get("/api/app/boot").json["user"]["role_label"] == "L2"
    assert assistant.post("/api/users", json={}).status_code == 403
    assert assistant.get("/api/institute/team").status_code == 403
    assert assistant.get(URL).status_code == 200
    assert admin.post("/api/users", json=dict(username="member", password="test",
        role="L1", student_scope="all", m1_access=1, detail_level="full")).status_code == 200
    member = login(site, "member")
    assert member.get("/platforms").location == "/app/handbook"
    assert member.get("/app/calendar").location == "/app/handbook"
    boot = member.get("/api/app/boot").json
    assert boot["user"]["role_label"] == "L1" and boot["nav"] == []
    assert boot["policy"]["student_scope"] == "none" and not boot["policy"]["m1_access"]
    for path in ["/booking", "/app/booking", "/api/users", "/api/bookings/week",
                 "/api/institute/activity", "/api/assessor/availability", "/m1", "/students"]:
        assert member.get(path).status_code == 403
    for path in ["/api/bookings/staff", "/api/booking", "/api/booking/intake", "/api/users"]:
        assert member.post(path, json={}).status_code == 403
    assert admin.put(f"/api/users/{new['id']}", json={"role": "L1"}).status_code == 200
    assert assistant.get("/api/users").status_code == 403
    assert assistant.get(URL).status_code == 403


def test_public_and_partner_capacity_and_assignment(site):
    office = db.get_default_location_id()
    a = db.create_user("first", "test", "L1", office_id=office)
    b = db.create_user("second", "test", "L1", office_id=office)
    first = login(site, "first", trained=True)
    second = login(site, "second", trained=True)
    admin = login(site, "owner")
    public = site.test_client()
    when = datetime.fromisoformat(slot().replace("|", "T"))
    assert db.effective_slot_capacity(office, when) == 0
    assert first.put(URL, json=plan(office, slot())).status_code == 200
    assert second.put(URL, json=plan(office, slot(), slot(12), days=14)).status_code == 200
    day = when.date()
    month = public.get(f"/api/availability/month?loc={office}").json
    assert month["open_days"][str(day)] and month["open_days"][slot(12)[:10]]
    assert not month["open_days"][slot(2)[:10]]
    week = admin.get(f"/api/bookings/week?loc={office}&start={day}").json
    cell = next(s for s in week["slots"] if s["date"] == str(day) and s["time"] == "10:00")
    assert cell["capacity"] == 2 and {x["id"] for x in cell["assessors"]} == {a, b}
    booking = db.add_booking("Assigned", when, location_id=office, capacity=4)
    db.assign_booking_assessor(booking, a)
    assert first.get(URL).json["meetings"][0]["student"] == "Assigned"
    assert second.get(URL).json["meetings"] == []
    assert first.put(URL, json=plan(office, revision=1)).status_code == 409
    assert public.post("/api/booking", json=dict(student_name="Other", location_id=office,
                                                 appointment_time=when.isoformat())).status_code == 200
    assert second.put(URL, json=plan(office, revision=1)).status_code == 409
    assert public.post("/api/booking", json=dict(student_name="Full", location_id=office,
                                                 appointment_time=when.isoformat())).status_code == 409
    slots = public.get(f"/api/availability?loc={office}&date={day}").json["slots"]
    assert not any(s["is_available"] for s in slots)
    assert "first" not in str(slots) and "Assigned" not in str(slots)
    assert not any(s["is_available"] for s in partner_reservations.get_availability(office, day)["slots"])
    db.update_booking_status(booking, "cancelled")
    assert first.put(URL, json=plan(office, revision=1)).status_code == 200


def test_office_change_validation_and_deactivation(site):
    sh, bj, other = [o["id"] for o in db.list_locations()]
    uid = db.create_user("member", "test", "L1", office_ids=[sh, bj])
    c = login(site, "member", trained=True)
    assert c.put(URL, json=plan(sh), headers={"X-CSRF-Token": ""}).status_code == 403
    assert c.put(URL, json=plan(other)).status_code == 403
    for payload in (plan(sh, slot(0)), plan(sh, slot(8)), plan(sh, slot(1, "12:00")),
                    plan(sh, days=30), dict(plan(sh), user_id=99)):
        assert c.put(URL, json=payload).status_code == 400
    assert c.put(URL, json=plan(sh, slot())).status_code == 200
    assert c.put(URL, json=plan(sh, slot(2))).status_code == 409
    assert c.put(URL, json=plan(bj, slot(2), revision=1)).status_code == 200
    assert c.get(URL).json["office_id"] == bj
    assert c.get(URL).json["availability"] == [slot(2)]
    assert db.effective_slot_capacity(sh, datetime.fromisoformat(slot().replace("|", "T"))) == 0
    when = datetime.fromisoformat(slot(2).replace("|", "T"))
    assert db.effective_slot_capacity(bj, when) == 1
    db.update_user(uid, is_active=0)
    assert db.effective_slot_capacity(bj, when) == 0


def test_last_seat_is_atomic(site):
    office = db.get_default_location_id()
    uid = db.create_user("member", "test", "L1")
    institute.publish(uid, plan(office, slot()))
    when = datetime.fromisoformat(slot().replace("|", "T"))

    def book(name):
        try:
            db.add_booking(name, when, location_id=office, capacity=4)
            return True
        except db.SlotUnavailable:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(book, ["one", "two"])) == 1


def test_activity(site):
    admin = login(site, "owner")
    sid = db.add_student("Testing")
    db.add_report(sid, db.booking_today(), "demo.pdf", "{}")
    db.add_booking("Testing", datetime.now(), student_id=sid, source="referral", requester_name="Referrer")
    db.add_booking("Another", datetime.now(), source="internal")
    path = "/api/institute/activity"
    assert admin.get(path).json["counts"] == dict(bookings=2, referrals=1, reports=1)
    assert admin.get(path + "?view=referrals&q=Referrer").json["total"] == 1
    assert admin.get(path + "?view=reports&q=Y4").json["rows"][0]["name"] == "Testing"


def test_signed_referral_on_family_intake(site, monkeypatch):
    import feishu_notify
    monkeypatch.setattr(feishu_notify, "notify_booking", lambda *args: None)
    admin = login(site, "owner")
    loc = db.get_default_location_id()
    invite = admin.post("/api/bookings/invite", json=dict(location_id=loc, source="referral")).json
    result = site.test_client().post("/api/booking/intake", json={
        "invite": invite["invite_token"], "location_id": loc, "student_name": "Test",
        "parent_name": "Parent", "parent_phone": "13800000000", "advisor_name": "Advisor",
        "appointment_time": slot().replace("|", "T"), "source": "internal"})
    assert result.status_code == 200, result.json
    referrals = admin.get("/api/institute/activity?view=referrals").json
    assert referrals["total"] == 1
    assert referrals["rows"][0]["requester_name"] == "owner"


def test_institute_has_no_automatic_seats_in_unstaffed_offices(site):
    sh, bj, _ = [o["id"] for o in db.list_locations()]
    db.create_user("legacy", "test", "advisor", is_assessor=1, office_id=sh)
    member = db.create_user("member", "test", "L1")
    when = datetime.fromisoformat(slot().replace("|", "T"))
    institute.publish(member, plan(sh, slot()))
    assert db.effective_slot_capacity(sh, when) == 1
    assert db.effective_slot_capacity(bj, when) == 0
    db.set_availability(when.date(), "10:00", False, sh)
    assert institute.calendar(member)["closures"][sh] == [slot()]
    with pytest.raises(db.SlotUnavailable):
        db.add_booking("closed", when, location_id=sh, capacity=4)


def test_upgrade_preserves_existing_admin_and_calendar(tmp_path, monkeypatch):
    from sqlalchemy import inspect, text

    engine = db.create_engine(f"sqlite:///{tmp_path}/upgrade.db")
    monkeypatch.setattr(db, "engine", engine)
    db.Base.metadata.create_all(engine)
    db.ensure_locations()
    office = db.get_default_location_id()
    uid = db.create_user("old", "test", "admin", is_assessor=1, office_id=office)
    when = datetime.fromisoformat(slot().replace("|", "T"))
    db.set_assessor_availability(uid, office, when.date(), [
        {"time_slot": "10:00", "is_available": False}])
    with engine.begin() as conn:
        for column in ("institute_level", "calendar_days", "calendar_revision"):
            conn.execute(text(f"ALTER TABLE users DROP COLUMN {column}"))
        conn.execute(text("ALTER TABLE locations DROP COLUMN staffed_calendar"))
    db._ensure_ops_schema()
    db._ensure_ops_schema()
    assert "calendar_days" in {c["name"] for c in inspect(engine).get_columns("users")}
    assert db.verify_user("old", "test")["institute_level"] == "L3"
    assert not db.get_location(office)["staffed_calendar"]
    assert db.effective_slot_capacity(office, when) == 0
    assert db.effective_slot_capacity(office, when.replace(hour=11)) == db.SLOT_CAPACITY
    engine.dispose()


def test_two_hour_window_pending_assigned_and_cancelled(site):
    office = db.get_default_location_id()
    a = db.create_user("member", "test", "L1")
    starts = [slot(1, t) for t in db.TIME_SLOTS]
    institute.publish(a, plan(office, *starts))
    when = datetime.fromisoformat(slot(1, "13:30").replace("|", "T"))
    day = when.date()
    bid = db.add_booking("Student", when, location_id=office, capacity=4)

    def public_times():
        rows = site.test_client().get(f"/api/availability?loc={office}&date={day}").json["slots"]
        return [s["time_slot"] for s in rows if s["is_available"]]

    expected = [t for t in db.TIME_SLOTS if t <= "11:00" or t >= "15:30"]
    assert public_times() == expected
    assert [s["appointment_time"][11:16] for s in partner_reservations.get_availability(office, day)["slots"]
            if s["is_available"]] == expected
    db.assign_booking_assessor(bid, a)
    assert public_times() == expected
    assert institute.calendar(a)["meetings"][0]["blocks"] == [
        slot(1, t) for t in ("13:00", "13:30", "14:00", "14:30", "15:00")]
    with pytest.raises(db.SlotUnavailable):
        db.add_booking("Overlap", when + timedelta(minutes=90), location_id=office, capacity=4)
    next_id = db.add_booking("Next", when + timedelta(hours=2), location_id=office, capacity=4)
    db.assign_booking_assessor(next_id, a)
    db.update_booking_status(bid, "cancelled")
    assert "13:30" in public_times() and "14:00" not in public_times()


def test_overlapping_team_coverage_and_assignment(site):
    office = db.get_default_location_id()
    a = db.create_user("one", "test", "L1")
    b = db.create_user("two", "test", "L1")
    institute.publish(a, plan(office, slot(), slot(1, "10:30")))
    institute.publish(b, plan(office, slot()))
    when = datetime.fromisoformat(slot().replace("|", "T"))
    later = when + timedelta(minutes=30)
    first = db.add_booking("First", when, location_id=office, capacity=4)
    second = db.add_booking("Second", later, location_id=office, capacity=4)
    with pytest.raises(institute.CalendarConflict):
        institute.publish(b, plan(office, revision=1))
    assert [s["id"] for s in db.get_assessor_candidates(db.get_booking_detail(first))] == [b]
    with pytest.raises(ValueError):
        db.assign_booking_assessor(first, a)
    db.assign_booking_assessor(second, a)
    # B can still take the existing pending appointment but is no longer
    # available for a third family.
    assert [s["id"] for s in db.get_assessor_candidates(db.get_booking_detail(first))] == [b]
    assert db.get_slot_assessors(office, when) == []
    with pytest.raises(ValueError):
        db.assign_booking_assessor(first, a)
    db.assign_booking_assessor(first, b)


def test_reschedule_can_overlap_own_booking_only(site):
    office = db.get_default_location_id()
    a = db.create_user("member", "test", "L1")
    institute.publish(a, plan(office, slot(), slot(1, "10:30")))
    actor = db.create_user("staff", "test", "L3")
    when = datetime.fromisoformat(slot().replace("|", "T"))
    bid = db.add_booking("First", when, created_by=actor, source="internal", location_id=office, capacity=4)
    db.assign_booking_assessor(bid, a)
    url = f"/api/availability?loc={office}&date={when.date()}&edit={bid}"
    assert site.test_client().get(url).status_code == 403
    assert login(site, "owner").get(url).status_code == 403
    client = login(site, "staff")
    assert [s["time_slot"] for s in client.get(url).json["slots"] if s["is_available"]] == ["10:00", "10:30"]
    assert client.get(url.replace("/api/availability?", "/api/bookings/staff/options?")).json["slots"] == client.get(url).json["slots"]
    result = client.patch(f"/api/bookings/staff/{bid}", json={
        "location_id": office, "original": [office, when.isoformat(), ""], "notes": "",
        "appointment_time": (when + timedelta(minutes=30)).isoformat()})
    assert result.status_code == 200, result.json
    assert not institute.calendar(a)["meetings"]
    assert db.effective_slot_capacity(office, when) == 0


def test_concurrent_half_hour_starts_share_one_facilitator(site):
    office = db.get_default_location_id()
    member = db.create_user("member", "test", "L1")
    institute.publish(member, plan(office, slot(), slot(1, "10:30"), slot(1, "13:00")))
    when = datetime.fromisoformat(slot().replace("|", "T"))

    def book(offset):
        try:
            db.add_booking("Family", when + timedelta(minutes=offset), location_id=office, capacity=4)
            return True
        except db.SlotUnavailable:
            return False

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(book, [0, 30])) == 1
    assert db.effective_slot_capacity(office, when.replace(hour=13)) == 1


def test_overlap_office_limit_and_non_overlapping_seats(site):
    office = db.get_default_location_id()
    when = datetime.fromisoformat(slot(1, "13:00").replace("|", "T"))
    for i in range(5):
        uid = db.create_user(f"member{i}", "test", "L1")
        institute.publish(uid, plan(office, *[slot(1, t) for t in db.TIME_SLOTS]))
    for n in range(4):
        db.add_booking("Family", when + timedelta(minutes=30 * n), location_id=office, capacity=4)
    assert db.effective_slot_capacity(office, when) == 1
    with pytest.raises(db.SlotUnavailable):
        db.add_booking("Extra", when, location_id=office, capacity=4)
    db.add_booking("Next", when + timedelta(hours=2), location_id=office, capacity=4)


def test_team_day_access_and_public_projection(site):
    sh, bj, sz = [r["id"] for r in db.list_locations()]
    a = db.create_user("team_a", "test", "L1", display_name="Alpha")
    b = db.create_user("team_b", "test", "L1", display_name="Beta")
    db.create_user("deputy", "test", "L3", office_id=sh)
    db.create_user("mentor", "test", "advisor")
    institute.publish(a, plan(sh, slot(), slot(1, "10:30")))
    institute.publish(b, plan(sh, slot(), slot(1, "10:30")))
    when = datetime.fromisoformat(slot().replace("|", "T"))
    day = when.date()
    path = f"/api/institute/team?date={day}"
    public = site.test_client()
    assert public.get(path).status_code == 401
    assert login(site, "team_a").get(path).status_code == 403
    assert login(site, "mentor").get(path).status_code == 403
    assert [o["id"] for o in login(site, "deputy").get(path).json["offices"]] == [sh]
    admin = login(site, "owner")
    assert admin.get("/api/institute/team?date=bad").status_code == 400
    assert admin.get("/api/institute/team?date=" + slot(30)[:10]).status_code == 400

    def snapshot():
        res = admin.get(path)
        assert res.status_code == 200 and "no-store" in res.headers["Cache-Control"]
        assert [o["id"] for o in res.json["offices"]] == [sh, bj, sz]
        return {s["time"]: s for s in res.json["offices"][0]["slots"]}

    def public_offices():
        offices = public.get("/api/locations?bookable=1").json["locations"]
        assert all(set(o) == {"id", "name", "can_book"} for o in offices)
        return [o["id"] for o in offices if o["can_book"]]

    assert snapshot()["10:00"]["remaining"] == 2 and public_offices() == [sh]
    bid = db.add_booking("Child", when, location_id=sh, capacity=4)
    cells = snapshot()
    assert cells["10:00"]["pending"] == 1 and cells["10:30"]["remaining"] == 1
    db.assign_booking_assessor(bid, a)
    cells = snapshot()
    assert cells["10:00"]["published"] == [a, b]
    assert cells["10:00"]["booked"] == 1 and cells["10:00"]["pending"] == 0
    assert cells["10:30"]["available"] == [b] and cells["10:30"]["busy"] == [a]
    db.set_availability(day, "10:00", False, sh)
    assert snapshot()["10:00"]["remaining"] == 0
    institute.publish(b, plan(bj, slot(), revision=1))
    assert public_offices() == [bj]
    assert snapshot()["10:30"]["remaining"] == 0
    for url in [f"/api/availability?loc={sh}&date={day}", f"/api/availability/month?loc={sh}"]:
        payload = public.get(url).json
        assert not any(word in str(payload) for word in (
            "Alpha", "Beta", "Child", "capacity", "remaining", "pending", "published", "assessor", "booked"))
    db.update_booking_status(bid, "cancelled")
    assert snapshot()["10:30"]["remaining"] == 1 and public_offices() == [sh, bj]


def test_manual_assignment_only_team_members_and_no_overwrite(site):
    office = db.get_default_location_id()
    admin = login(site, "owner")
    legacy = db.create_user("oldteacher", "test", "advisor", is_assessor=1, office_id=office)
    when = datetime.fromisoformat(slot().replace("|", "T"))
    db.set_assessor_availability(legacy, office, when.date(), [{"time_slot":"10:00", "is_available":True}])
    a = db.create_user("la", "test", "L1")
    b = db.create_user("lb", "test", "L1")
    assert db.effective_slot_capacity(office, when) == 0
    for uid in (a, b):
        institute.publish(uid, plan(office, slot()))
    assert db.effective_slot_capacity(office, when) == 2
    client = site.test_client()
    response = client.post("/api/booking", json=dict(student_name="Student", location_id=office,
                                                     appointment_time=when.isoformat()))
    assert response.status_code == 200
    path = f"/api/institute/team?date={when.date()}"
    row, = admin.get(path).json["queue"]
    assert row["name"] == "Student"
    assert not institute.calendar(a)["meetings"] and not institute.calendar(b)["meetings"]
    endpoint = f"/api/institute/team/{row['id']}"
    assert {p["id"] for p in admin.get(endpoint).json["candidates"]} == {a, b}
    payload = dict(office_id=office, when=row["when"], assessor_id=a)
    assert login(site, "la").post(endpoint, json=payload).status_code == 403
    assert admin.post(endpoint, json=payload, headers={"X-CSRF-Token":""}).status_code == 403
    assert admin.post(endpoint, json=dict(payload,assessor_id=legacy)).status_code == 409
    assert admin.post(endpoint, json=dict(payload,when="wrong")).status_code == 409
    assert admin.post(endpoint, json=payload).status_code == 200
    assert admin.post(endpoint, json=dict(payload,assessor_id=b)).status_code == 409
    assert not admin.get(path).json["queue"]
    assert institute.calendar(a)["meetings"][0]["student"] == "Student"
    assert not institute.calendar(b)["meetings"]
