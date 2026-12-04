"""Unified teaching inputs, pinned report authorization and lesson personalization."""
import pytest

from m1 import plan_context, plan_pipeline, plan_store as store
from test_m1_store import m1db
from test_m1dp_api import plan_client, _login
from test_m1dp_store import _goal, _published_prep


@pytest.mark.parametrize("direct", [False, True])
def test_unified_creation_and_confirmation(plan_client, m1db, monkeypatch, direct):
    launched = []
    def launch(plan_id, kind, **kwargs):
        launched.append((kind, kwargs))
        return "a" * 32
    monkeypatch.setattr("m1.plan_jobs.launch_job", launch)
    _login(plan_client, m1db.alice_id, "advisor", "Alice")
    payload = {"student_id": m1db.student_id, "block_no": 1,
               "period_start": "2026-11-17", "period_end": "2026-12-15"}
    if direct:
        payload["source_mode"] = "mentor_inputs"
    else:
        prep, report = _published_prep(m1db)
        payload["prep_id"] = prep["id"]
        assert plan_client.post("/api/m1/plans", json=payload).status_code == 400
        payload["authorized_report_rev"] = report["rev"]
    created = plan_client.post("/api/m1/plans", json=payload)
    assert created.status_code == 201, created.json
    assert [job[0] for job in launched] == ([] if direct else ["plan_inputs"])
    plan = created.json["plan"]
    pid = plan["id"]
    html = plan_client.get(f"/m1/plans/{pid}").get_data(as_text=True)
    assert 'id="development-needs"' in html and 'id="personalNotes"' in html
    assert 'data-role="confirm-brief"' not in html
    plan = store.save_inputs(pid, plan["rev"], {"source_notes": "喜欢画画，在小组发言时紧张", "age": "13 岁"})
    def extract(prompt):
        assert "喜欢画画" in prompt
        return {"needs": "练习小组表达", "interests": "画画"}
    monkeypatch.setattr(plan_pipeline, "call_model", extract)
    plan = plan_pipeline.read_report(pid, expected_rev=plan["rev"])
    assert plan["inputs"]["development_schema"] == 2
    assert plan["inputs"]["needs"]["text"] == "练习小组表达"
    assert plan["inputs"]["age"]["text"] == "13 岁"
    plan = store.save_goals(pid, plan["rev"], [_goal(locked=False)])
    plan = store.save_personal(pid, plan["rev"], "采用书面互动，避免公开表演")
    store.add_file(pid, filename="补充.txt", text="课后练习安排在周末")
    assert plan_client.post(f"/api/m1/plans/{pid}/generate",
                            json={"rev": plan["rev"], "confirm_inputs": True}).status_code == 409
    plan = store.get_plan(pid)
    response = plan_client.post(f"/api/m1/plans/{pid}/generate",
                                json={"rev": plan["rev"], "confirm_inputs": True})
    assert response.status_code == 202, response.json
    plan = store.get_plan(pid)
    store.require_confirmed_input(plan)
    assert plan["goals"][0]["locked"]
    context = plan_context.teaching_payload(plan)
    assert context["personalization_request"] == {"notes": "采用书面互动，避免公开表演",
                                                "attachments": ["课后练习安排在周末"]}
    def review(prompt):
        assert "课后练习安排在周末" in prompt and "公开表演" in prompt
        return {"ok": False, "reason": "活动要求公开表演"}
    monkeypatch.setattr(plan_pipeline, "call_model", review)
    with pytest.raises(plan_pipeline.PlanError, match="个性化教学核对未通过"):
        plan_pipeline.verify_personalization(plan, {"sessions": []})

    from test_m1dp_pipeline import FakeModel
    fake = FakeModel()
    def generate(prompt):
        if prompt.startswith("核对教学计划"):
            return {"ok": True}
        assert "课后练习安排在周末" in prompt and "避免公开表演" in prompt
        return fake(prompt)
    monkeypatch.setattr(plan_pipeline, "call_model", generate)
    version_id = plan_pipeline.generate(pid)
    doc = store.get_version(version_id)["doc"]
    assert len(doc["sessions"]) == 3
    printed = plan_client.get(f"/m1/plans/{pid}/print").get_data(as_text=True)
    assert "练习小组表达" in printed and "13 岁" in printed
    assert "采用书面互动，避免公开表演" not in printed
    plan = store.get_plan(pid)
    updated = store.save_personal(pid, plan["rev"], "只做书面练习")
    with pytest.raises(store.StatusError, match="统一确认"):
        store.require_confirmed_input(updated)
