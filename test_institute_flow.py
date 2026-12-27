"""Office authorization regressions for the institute calendars."""
from datetime import datetime

import db
import institute
from test_institute import login, plan, site, slot


def test_revoked_office_no_longer_exposes_assigned_student(site):
    first, other, *_ = [office["id"] for office in db.list_locations()]
    member = db.create_user("teacher", "test", "L1", office_ids=[first, other])
    institute.publish(member, plan(first, slot()))
    when = datetime.fromisoformat(slot().replace("|", "T"))
    booking = db.add_booking("Private Student", when, location_id=first, capacity=4)
    db.assign_booking_assessor(booking, member)
    client = login(site, "teacher", trained=True)
    assert client.get("/api/institute/calendar").json["meetings"][0]["student"] == "Private Student"
    db.update_user(member, office_ids=[other])
    assert client.get("/api/institute/calendar").json["meetings"] == []


def test_scoped_admin_activity_and_allocation(site):
    first, other, *_ = [office["id"] for office in db.list_locations()]
    db.create_user("deputy", "test", "L3", office_id=first)
    when = datetime.fromisoformat(slot().replace("|", "T"))
    db.add_booking("Local Student", when, location_id=first, source="referral")
    hidden = db.add_booking("Private Student", when, location_id=other, source="referral")
    client = login(site, "deputy")
    for view in ("bookings", "referrals"):
        path = f"/api/institute/activity?view={view}"
        result = client.get(path).json
        assert result["total"] == result["counts"][view] == 1
        assert [row["name"] for row in result["rows"]] == ["Local Student"]
        assert client.get(path + "&q=Private").json["total"] == 0
    path = f"/api/institute/team/{hidden}"
    assert client.get(path).status_code == 403
    assert client.post(path, json={"assessor_id": 1}).status_code == 403


def test_admin_provisions_teacher_and_teacher_changes_only_own_password(site):
    owner = login(site, "owner")
    office = db.get_default_location_id()
    for level in ["L1", "L2"]:
        username = "teacher" + level
        result = owner.post("/api/users", json={"username":username, "password":"test",
            "role":level, "display_name":"试用老师", "office_ids":[office], "office_id":office})
        assert result.status_code == 200, result.json
        client = login(site, username)
        if level == "L1":
            assert client.get("/platforms").location == "/app/handbook"
            assert client.get("/api/institute/calendar").status_code == 403
        else:
            assert client.get("/platforms").location == "/app/calendar"
            assert client.get("/api/institute/calendar").json["office_id"] == office
        change = dict(current_password="test", new_password="example-new", confirm_password="example-new")
        url = "/api/account/password"
        assert client.post(url, json=change, headers={"X-CSRF-Token":""}).status_code == 403
        assert client.post(url, json={**change, "user_id":1}).status_code == 400
        assert client.post(url, json={**change, "current_password":"wrong"}).status_code == 400
        assert client.post(url, json=change).status_code == 200
        assert not db.verify_user(username, "test")
        assert db.verify_user(username, "example-new")["role"] == level
        assert client.get("/api/users").status_code == 403
        assert client.get("/api/institute/team").status_code == 403
        assert client.post("/api/users", json={"role":"L3"}).status_code == 403


def test_schema_upgrade_does_not_restore_revoked_offices(site):
    uid = db.create_user("teacher", "test", "L2")
    with db.engine.begin() as conn:
        conn.execute(db.text("DELETE FROM user_offices WHERE user_id=:uid"), {"uid": uid})
    db._ensure_ops_schema()
    with db.engine.connect() as conn:
        assert not conn.scalar(db.text("SELECT count(*) FROM user_offices WHERE user_id=:uid"), {"uid": uid})
