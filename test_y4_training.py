"""Training is private staff content and grants no other staff privileges."""
import re

import db
from test_institute import site, login


URL = "/api/institute/training/y4"


def test_y4_training_access(site):
    assert site.test_client().get(URL).status_code == 401
    for role in ["L1", "L2", "admin", "viewer", "front", "booking"]:
        username = "y4_" + role.lower()
        db.create_user(username, "test", role, office_id=db.get_default_location_id())
        client = login(site, username, trained=role == "L1")
        response = client.get(URL)
        if role not in ("L1", "L2", "admin"):
            assert response.status_code == 403
            continue
        assert response.status_code == 200
        assert response.cache_control.no_store
        assert set(response.json) == {"faq", "reference", "oral", "exam"}
        handbook, questions = response.json["faq"].split("附录　家长与学生常见问题")
        assert len(re.findall(r"^[一二三四]　", handbook, re.M)) == 4
        parents, students = questions.split("学生问答")
        assert len(re.findall(r"^\d+　", parents, re.M)) == 19
        assert len(re.findall(r"^\d+　", students, re.M)) == 7
        assert len(re.findall(r"^第.章　", response.json["reference"], re.M)) == 4
        assert len(re.findall(r"^第 \d+ 题　", response.json["oral"], re.M)) == 8
        assert "追问评分要点" not in response.get_data(as_text=True)
        for value in response.json.values():
            assert "feishu.cn/minutes" not in value and "复制给 AI 的评分指令" not in value
        if role != "admin":
            assert client.get("/api/institute/team").status_code == 403
            assert client.get("/app/institute").status_code == 403


def test_tablet_pin_is_explicit_and_private(site, monkeypatch):
    path = URL + "/tablet-pin"
    monkeypatch.setenv("Y4_TABLET_PIN", "032187")
    assert site.test_client().post(path).status_code == 401
    for role in ("L1", "L2", "viewer"):
        db.create_user("tablet_" + role, "test", role, office_id=db.get_default_location_id())
        assert login(site, "tablet_" + role).post(path).status_code == 403
    client = login(site, "tablet_L1", trained=True)
    assert client.post(path, headers={"X-CSRF-Token": ""}).status_code == 403
    for public in (URL, "/api/app/boot", "/app/handbook"):
        assert b"032187" not in client.get(public).data
    result = client.post(path)
    assert result.json == {"pin": "032187"}
    assert result.cache_control.no_store and result.cache_control.private
    monkeypatch.delenv("Y4_TABLET_PIN")
    assert client.post(path).status_code == 503
