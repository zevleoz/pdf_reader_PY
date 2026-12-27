import db
from test_institute import site, login
from test_y4_oral import pair, upload, MATERIAL, URL
import y4_oral as oral


def test_private_pages_and_progress(pair, site):
    learner, admin = pair
    for page in ("handbook", "journey"):
        assert learner.get("/app/" + page).status_code == 200
        assert site.test_client().get("/app/" + page).status_code == 302
    assert learner.get("/app/institute/oral").status_code == 403
    progress = URL + "/progress"
    payload = dict(step="faq-abcde123", done=True)
    assert learner.put(progress, json=payload, headers={"X-CSRF-Token": ""}).status_code == 403
    for step in ("passed", "session-11", "mock", "video", "session-1"):
        assert learner.put(progress, json=dict(step=step, done=True)).status_code in (400, 403)
    assert learner.put(progress, json=dict(payload, uid=1)).status_code == 400
    assert learner.put(progress, json=payload).json["marks"] == [payload["step"]]
    assert login(site, "trainee").get(MATERIAL).json["exam"]["marks"] == [payload["step"]]
    assert not admin.get(MATERIAL).json["exam"]["marks"]
    assert learner.put(progress, json=dict(payload, done=False)).json["marks"] == []


def test_only_reviewer_can_release_practice(pair):
    learner, admin = pair
    uid = db.get_user_by_username("trainee")["id"]
    pid = admin.post(URL+"/paper", json={"codes":["A04"],"current":0}).json["paper"]
    approve = URL + "/approve/" + str(uid)
    payload = {"paper":pid}
    assert learner.post(approve, json=payload).status_code == 403
    assert admin.post(approve, json=payload, headers={"X-CSRF-Token":""}).status_code == 403
    assert admin.post(approve, json=payload).status_code == 409
    aid = upload(learner, target=str(pid)+"/A04").json["id"]
    assert admin.post(approve, json=payload).status_code == 409
    with db.Session(db.engine) as s:
        a = s.get(oral.Answer, aid)
        a.state, a.final = "final", 8
        s.commit()
    assert admin.post(approve, json=payload).status_code == 200
    for step in ("video", "session-1", "mock"):
        assert learner.put(URL+"/progress", json=dict(step=step, done=True)).status_code == 200
    assert "passed" in learner.get(MATERIAL).json["exam"]["marks"]
    assert "mock" in admin.get(URL+"/reviews").json["milestones"][str(uid)]
    assert db.get_user_by_id(uid)["role"] == "L1"
