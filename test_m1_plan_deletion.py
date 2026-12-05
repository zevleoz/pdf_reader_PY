"""Deletion is limited to the selected, visible draft and its own children."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from m1 import plan_collaboration as collab, plan_store as plans, report_store
from test_m1_store import m1db
from test_m1dp_api import plan_client, _login
from test_m1dp_store import _approved_plan, _create, _goal, _published_prep


def test_delete_review_with_attachment_and_reuse_block(plan_client, m1db):
    prep, report = _published_prep(m1db)
    plan = _create(m1db, prep, report)
    pid = plan["id"]
    url = f"/api/m1/plans/{pid}"
    plan = plans.save_goals(pid, plan["rev"], [_goal()])
    version = plans.add_version(pid, part="internal", kind="ai_draft", doc={"sessions": []})
    plans.finish_generation(pid, "internal", version_id=version["id"])
    path = plans.plan_upload_dir(pid) / "notes.txt"
    path.parent.mkdir(parents=True)
    path.write_text("sample")
    attachment = plans.add_file(pid, filename=path.name, stored_path=str(path))
    _login(plan_client, m1db.alice_id, "advisor", "Alice")
    assert 'data-delete-plan=' in plan_client.get(f"/m1/plans/{pid}").text
    assert plan_client.get("/api/m1/plans").json["plans"][0]["can_delete"]
    rev = plans.get_plan(pid)["rev"]
    assert plan_client.delete(url, json={}).status_code == 400
    assert plan_client.delete(url, json={"rev": rev - 1}).status_code == 409
    assert path.exists()
    assert plan_client.delete(url, json={"rev": rev}).status_code == 200
    assert not path.exists() and plans.get_version(version["id"]) is None
    assert plan_client.get(url).status_code == 404
    assert plan_client.get("/api/m1/plans").json["plans"] == []
    assert report_store.get_report(prep["id"])["id"] == report["id"]
    replacement = _create(m1db, prep, report)
    assert replacement["id"] != pid and replacement["block_no"] == plan["block_no"]
    assert plans.add_file(replacement["id"], filename="new")["id"] != attachment["id"]
    assert plan_client.delete(url, json={"rev": rev}).status_code == 404


def test_direct_creator_permissions_and_active_editor(plan_client, m1db):
    _login(plan_client, m1db.alice_id, "advisor", "Alice")
    plan = plan_client.post("/api/m1/plans", json={
        "source_mode": "mentor_inputs", "student_id": m1db.student_id, "block_no": 1,
        "period_start": "2026-12-01", "period_end": "2026-12-20"}).json["plan"]
    url = "/api/m1/plans/%d" % plan["id"]
    _login(plan_client, m1db.bob_id, "advisor", "Bob")
    assert plan_client.delete(url, json={"rev": plan["rev"]}).status_code == 404
    with Session(m1db.engine) as sess:
        sess.add(collab.PlanTeamMember(student_id=m1db.student_id, user_id=m1db.bob_id))
        sess.commit()
    assert plan_client.delete(url, json={"rev": plan["rev"]}).status_code == 403
    with Session(m1db.engine) as sess:
        sess.add(collab.PlanEditLease(plan_id=plan["id"], section_key="goals", user_id=m1db.bob_id,
                 tab_id="tab", token="lease", expires_at=datetime.utcnow() + timedelta(minutes=2)))
        sess.commit()
    _login(plan_client, m1db.alice_id, "advisor", "Alice")
    result = plan_client.delete(url, json={"rev": plan["rev"]})
    assert result.status_code == 409 and "正在编辑" in result.json["error"]


@pytest.mark.parametrize("status", ["approved", "generating", "parent"])
def test_protected_plans_have_no_delete_action(plan_client, m1db, status):
    plan = _approved_plan(m1db)
    if status != "approved":
        plan = plans.reopen(plan["id"], m1db.alice_id)
        if status == "generating":
            plans.begin_generation(plan["id"])
        else:
            with Session(m1db.engine) as sess:
                sess.get(plans.M1Plan, plan["id"]).parent_status = "exported"
                sess.commit()
    _login(plan_client, m1db.alice_id, "advisor", "Alice")
    plan = plans.get_plan(plan["id"])
    assert not plan_client.get("/api/m1/plans").json["plans"][0]["can_delete"]
    assert plan_client.delete("/api/m1/plans/%d" % plan["id"], json={"rev": plan["rev"]}).status_code == 409
