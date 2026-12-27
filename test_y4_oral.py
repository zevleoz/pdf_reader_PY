import json

import pytest

import db
import y4_oral as oral
from test_institute import site, login

URL = "/api/institute/oral"
MATERIAL = "/api/institute/training/y4"
REVIEWS = URL + "/reviews"


@pytest.fixture()
def pair(site):
    db.create_user("trainee","test","L1")
    return login(site, "trainee", trained=True), login(site, "owner")


def upload(client, seconds=180, target="0/A04"):
    return client.post(URL+"/submit/"+target, data=oral.wav(b"\x02\x01"*oral.RATE*seconds),
                       content_type="audio/wav")


def test_bank_and_permissions(pair, site):
    member, admin = pair
    info = admin.get(REVIEWS).json
    assert len(info["bank"]) == 100
    assert len({q["extra"] for q in info["bank"]}) == 100
    assert all("追问评分要点" in q["key"] for q in info["bank"])
    assert site.test_client().get(REVIEWS).status_code == 401
    assert member.get(REVIEWS).status_code == 403
    assert member.post(URL+"/paper",json={"codes":["A01"]}).status_code == 403
    assert admin.post(URL+"/paper",json={"codes":["A01","A01"],"current":0}).status_code == 400
    chosen = admin.post(URL+"/paper",json={"codes":["E05","J10"],"current":0}).json["paper"]
    page=member.get(MATERIAL).json
    assert page["exam"]["codes"] == ["E05","J10"] and "A01" not in page["oral"]
    assert "追问评分要点" not in page["oral"] and page["oral"].count("补充材料　")==2
    assert upload(member).status_code==409
    assert upload(member,target=str(chosen)+"/E05").status_code==200


def test_duration_and_retake(pair):
    member, admin=pair
    assert upload(member,179).status_code==400
    assert member.post(URL+"/submit/0/A04",data=b"BROKEN",content_type="audio/wav").status_code==400
    assert member.post(URL+"/submit/0/A04",data=oral.wav(bytes(2*oral.RATE*180)),
                       content_type="audio/wav").status_code==400
    result=upload(member)
    assert result.status_code==200 and result.json["duration"]==180
    assert upload(member).status_code==409
    item=REVIEWS+"/"+str(result.json["id"])
    assert member.get(item).status_code==member.get(item+"/audio").status_code==403
    assert member.post(item+"/grade",json={}).status_code==403
    assert admin.get(item+"/audio",headers={"Range":"bytes=0-3"}).data==b"RIFF"
    for seconds in (179,181,True,None):
        r=admin.post(item+"/grade",json=dict(seconds=seconds,transcript="证明",checked=True,revision=0))
        assert r.status_code==400
    assert admin.post(item+"/retake",json=dict(revision=0,reason="有效时长不够")).status_code==200
    assert member.get(MATERIAL).json["exam"]["states"]["A04"]=="retake"
    assert upload(member).status_code==200
    assert admin.get(REVIEWS).json["rows"][0]["attempt"]==2


def test_ai_review(pair, monkeypatch):
    member,admin=pair
    aid=upload(member,182).json["id"]
    target=REVIEWS+"/"+str(aid)
    def act(op,rev,**kw):
        return admin.post(target+"/"+op,json=dict(revision=rev,**kw))
    monkeypatch.delenv("DASHSCOPE_API_KEY",raising=False)
    assert act("transcribe",0).status_code==503
    monkeypatch.setenv("DASHSCOPE_API_KEY","fake-test")
    transcript="同一位置与任务完成水平要分开。"
    items=[dict(score=2,quote="同一位置",reason="解释了参照") for i in range(5)]
    def fake(messages,model,*args):
        if model=="qwen3-asr-flash":
            return transcript
        assert "追问评分要点" in messages[1]["content"]
        assert "trainee" not in str(messages)
        return json.dumps(dict(items=items,flag="需回听",feedback="核实档位",followup="怎样核实？",total=99))
    monkeypatch.setattr(oral,"chat",fake)
    draft=act("transcribe",0).json
    assert draft["transcript"].count(transcript)==2
    assert act("save",0,transcript="outdated").status_code==409
    assert act("save",1,transcript=transcript).status_code==200
    args=dict(transcript=transcript,seconds=180,checked=True)
    items[0]["quote"]="没有说过"
    assert act("grade",2,**args).status_code==502
    items[0]["quote"]="同一位置"
    items[0]["score"]=3
    assert act("grade",2,**args).status_code==502
    items[0]["score"]=1
    grade=act("grade",2,**args).json
    assert grade["assessment"]["total"]==9 and grade["seconds"]==180
    scores=[2]*5
    assert act("final",3,scores=scores).status_code==400
    final=act("final",3,scores=scores,reason="回听核实").json
    assert final["final"]==10 and final["assessment"]["total"]==9
    assert act("retake",4,reason="重录").status_code==409
    assert "assessment" not in str(member.get(MATERIAL).json["exam"])


def test_provider_formats_without_network(monkeypatch):
    import io
    import ai_client
    seen=[]
    def intercept(req, **kwargs):
        seen.append((req.full_url, json.loads(req.data)))
        return io.BytesIO(b'{"choices":[{"message":{"content":"ok"}}]}')
    monkeypatch.setenv("DASHSCOPE_API_KEY","fake-key")
    monkeypatch.setenv("Y4_DASHSCOPE_WORKSPACE_ID","test-workspace")
    monkeypatch.setattr(ai_client,"urlopen_with_retry",intercept)
    assert oral.transcribe(oral.wav(bytes(oral.RATE*2*180))) == "[00:00] ok"
    assert len(seen)==1 and seen[0][0].startswith("https://test-workspace.cn-beijing.maas.aliyuncs.com/")
    voice=seen[0][1]
    assert voice["messages"][0]["content"][0]["input_audio"]["data"].startswith("data:audio/wav;base64,")
    assert "temperature" not in voice and voice["asr_options"]["enable_itn"] is False
    oral.chat([dict(role="user",content="JSON")],"qwen-plus")
    assert seen[1][1]["response_format"]["type"]=="json_object"
    assert "input_audio" not in str(seen[1])
