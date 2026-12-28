"""Exercise the progressive gates with real sessions and temporary staff records."""
import db
from staff_learning import chapter_ids, question_ids
from test_institute import login, site

API = "/api/institute/learning"
TRAINING = "/api/institute/training/y4"
CALENDAR = "/api/institute/calendar"
PROGRESS = "/api/institute/oral/progress"
SUBMIT = "/api/institute/oral/submit/0/A04"


def read(client, key, *, chapters_only=False):
    ids = chapter_ids(key)
    if key == "faq" and not chapters_only:
        ids.update(question_ids())
    assert len(ids) > 1
    for step in ids:
        assert client.put(PROGRESS, json=dict(step=step, done=True)).status_code == 200


def test_progressive_access(site):
    uid = db.create_user("learner", "test", "L1")
    c = login(site, "learner")
    assert c.get("/api/app/boot").json["learning"] == dict(handbook=False, enrolled=False, quiz=False, home="handbook")
    for path in ["/", "/platforms", "/app/", "/app/calendar/", "/app/journey?view=quiz"]:
        assert c.get(path).location == "/app/handbook"
    assert c.get(CALENDAR).status_code == c.put(CALENDAR, json={}).status_code == 403
    assert c.post(SUBMIT).status_code == 403
    data = c.get(TRAINING).json
    assert data["faq"] and not data["reference"] and not data["oral"] and not data["exam"]["codes"]
    assert c.put(PROGRESS, json=dict(step="reference-abcdef12", done=True)).status_code == 403
    assert c.post(API, json={"action":"handbook"}).status_code == 409
    read(c, "faq", chapters_only=True)
    assert c.post(API, json={"action":"handbook"}).status_code == 409
    questions = question_ids()
    assert len(questions) == 26 and not questions.intersection(chapter_ids("faq"))
    last = questions.pop()
    for step in questions:
        assert c.put(PROGRESS, json=dict(step=step, done=True)).status_code == 200
    c = login(site, "learner")
    assert questions.issubset(c.get(TRAINING).json["exam"]["marks"])
    assert c.post(API, json={"action":"handbook"}).status_code == 409
    assert c.get(CALENDAR).status_code == 403
    assert c.put(PROGRESS, json=dict(step=last, done=True)).status_code == 200
    c = login(site, "learner")
    assert c.get(CALENDAR).status_code == 403
    assert c.post(API, json={"action":"handbook"}, headers={"X-CSRF-Token":""}).status_code == 403
    assert c.post(API, json={"action":"handbook", "uid":uid}).status_code == 400
    for payload in [{"action":"enroll"}, {"action":"quiz"}, {"home":"calendar"}]:
        assert c.post(API, json=payload).status_code == 403
    for _ in range(2):
        assert c.post(API, json={"action":"handbook"}).status_code == 200
    assert c.get("/platforms").location == "/app/calendar"
    assert c.get(CALENDAR).status_code == 200
    assert not c.get(TRAINING).json["reference"]
    assert c.get("/app/journey?view=book").location == "/app/journey"
    assert c.post(API, json={"action":"quiz"}).status_code == 403
    assert c.post(API, json={"home":"journey"}).status_code == 403
    assert c.post(API, json={"home":"//invalid"}).status_code == 400
    assert c.post(API, json={"action":"enroll"}).status_code == 200
    data = c.get(TRAINING).json
    assert data["reference"] and not data["oral"] and not data["exam"]["codes"]
    assert c.post(API, json={"home":"journey"}).status_code == 200
    assert c.post(API, json={"action":"quiz"}).status_code == 409
    assert c.get("/app/journey?view=quiz").location == "/app/journey"
    assert c.post(SUBMIT).status_code == 403
    read(c, "reference")
    assert c.post(API, json={"action":"quiz"}).status_code == 200
    assert c.get("/app/journey?view=quiz").status_code == 200
    assert c.get(TRAINING).json["exam"]["codes"]
    assert login(site, "learner").get("/platforms").location == "/app/journey"
    assert db.get_user_by_id(uid)["role"] == "L1"
    db.create_user("other", "test", "L1")
    assert login(site, "other").get("/platforms").location == "/app/handbook"
    assert login(site, "owner").post(API, json={"action":"enroll"}).status_code == 403


def test_missing_materials_fail_closed(site, monkeypatch, tmp_path):
    from scripts.check_staff_training import main
    main()
    db.create_user("blocked", "test", "L1")
    client = login(site, "blocked")
    monkeypatch.setenv("Y4_TRAINING_DIR", str(tmp_path / "absent"))
    assert client.get(TRAINING).status_code == 503
    assert client.post(API, json={"action":"handbook"}).status_code == 503
    assert client.get(CALENDAR).status_code == 403
    assert login(site, "owner").get("/api/institute/oral/reviews").status_code == 503
