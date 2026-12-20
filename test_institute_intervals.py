from datetime import datetime, timedelta

import pytest
from sqlalchemy import text
import db
import institute
from test_institute import site, login, slot, plan, URL


def at(t):
    return datetime.fromisoformat(slot(1, t).replace("|", "T"))


def test_all_levels_publish_and_admin_keeps_scope(site):
    office = db.get_default_location_id()
    owner = login(site, "owner")
    uid = db.get_user_by_username("owner")["id"]
    l2 = db.create_user("two", "test", "L2")
    for client in (login(site,"two"), owner):
        assert client.get(URL).json["interval"] == 120
        response = client.put(URL, json=dict(plan(office, slot()), interval=30))
        assert response.status_code == 200, response.json
        assert response.json["interval"] == 30
    assert db.list_user_office_ids(uid) == []
    assert len(owner.get("/api/institute/team?date=" + slot()[:10]).json["offices"]) == 3
    assert db.effective_slot_capacity(office, at("10:00")) == 2
    for teacher in (l2, uid):
        bid = db.add_booking("Demo", at("10:00"), location_id=office, capacity=4)
        db.assign_booking_assessor(bid, teacher, require_l1=True)
        assert len(institute.calendar(teacher)["meetings"]) == 1
    assert owner.put(f"/api/users/{uid}", json={"role":"L2"}).status_code == 400


@pytest.mark.parametrize("interval",[30,60,90,120])
def test_spacing_and_pending(site, interval):
    office = db.get_default_location_id()
    uid = db.create_user("one", "test", "L1")
    slots = [slot(1,t) for t in db.TIME_SLOTS]
    institute.publish(uid, dict(plan(office, *slots), interval=interval))
    first = at("13:00")
    bid = db.add_booking("One", first, location_id=office, capacity=4)
    for assigned in (False, True):
        if assigned:
            db.assign_booking_assessor(bid, uid)
        for minutes in (30,60,90,120):
            assert db.effective_slot_capacity(office, first+timedelta(minutes=minutes)) == int(minutes>=interval)
    if interval < 120:
        bid2 = db.add_booking("Two", first+timedelta(minutes=interval), location_id=office, capacity=4)
        with pytest.raises(institute.CalendarConflict):
            institute.publish(uid, dict(plan(office, *slots, revision=1), interval=120))
        db.assign_booking_assessor(bid2, uid)
        with pytest.raises(institute.CalendarConflict):
            institute.publish(uid, dict(plan(office, *slots, revision=1), interval=120))
    with pytest.raises(ValueError):
        institute.publish(uid, dict(plan(office,*slots, revision=1), interval=15))


def test_new_interval_protects_unassigned_pair(site):
    office = db.get_default_location_id()
    uid = db.create_user("one", "test", "L2")
    slots = [slot(1,"13:00"), slot(1,"13:30")]
    institute.publish(uid, dict(plan(office,*slots), interval=30))
    for t in ("13:00","13:30"):
        db.add_booking("Demo", at(t), location_id=office, capacity=4)
    with pytest.raises(institute.CalendarConflict):
        institute.publish(uid, dict(plan(office,*slots,revision=1), interval=60))


def test_existing_l2_downgrade(site):
    uid = db.create_user("before", "test", "admin")
    with db.engine.begin() as conn:
        conn.execute(text("UPDATE users SET institute_level='L2' WHERE id=:id"), {"id":uid})
    db._ensure_ops_schema()
    db._ensure_ops_schema()
    client = login(site, "before")
    assert client.get("/api/users").status_code == 403
    assert len(client.get(URL).json["offices"]) == 3
