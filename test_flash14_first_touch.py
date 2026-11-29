"""Flash 14 审计：First Touch 与 Copilot 27 条路由的运行时契约。

沿用 ``test_copilot_routes.py`` 的 Flask/DB fixture；每个测试对应清单中的一条
路由或一个跨路由契约（角色、修订号、作业状态、导出格式）。
"""
from __future__ import annotations

import io
import json
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

import app_utils
import db as _db
import growth_talk_store as store
from growth_talk import copilot, copilot_report, jobs
from growth_talk.analysis import AnalysisError

from test_copilot_routes import (  # noqa: F401
    _fake_quadrant, _inline_jobs, _ready_session, client, login_as, qdb,
)

RESTRICTED = "当前账号不能查看 First Touch 内容"
SCHEMA_PATH = Path(__file__).parent / "docs/integrations/first-touch-activity-hub/api-profile.schema.json"


def _users(qdb) -> dict:
    """额外账号：管理员、只读（完整）、只读（概要）、概要顾问、前台。"""
    with Session(qdb.engine) as sess:
        admin = _db.User(username="root", password_hash="x", role="admin")
        viewer_full = _db.User(username="vfull", password_hash="x", role="viewer",
                               detail_level="full")
        viewer_summary = _db.User(username="vsum", password_hash="x", role="viewer")
        advisor_summary = _db.User(username="alice-sum", password_hash="x",
                                   role="advisor", advisor_name="Alice",
                                   detail_level="summary")
        front = _db.User(username="front", password_hash="x", role="front",
                         office_id=None)
        sess.add_all([admin, viewer_full, viewer_summary, advisor_summary, front])
        sess.commit()
        return {"admin": admin.id, "viewer_full": viewer_full.id,
                "viewer_summary": viewer_summary.id,
                "advisor_summary": advisor_summary.id, "front": front.id}


@pytest.fixture()
def accounts(qdb):
    return _users(qdb)


def _as_admin(client, qdb, accounts):
    login_as(client, qdb, role="admin", advisor_name="", display_name="Root",
             user_id=accounts["admin"])


def _as_viewer(client, qdb, accounts):
    login_as(client, qdb, role="viewer", advisor_name="", display_name="Viewer",
             user_id=accounts["viewer_full"], detail_level="full")


@pytest.fixture()
def ready(client, qdb, monkeypatch):
    """准备一条 phase=6 的会谈，并让 LLM 与象限计算走本地桩。"""
    _inline_jobs(monkeypatch)
    monkeypatch.setattr(copilot, "call_model", lambda _prompt: {
        "recommendations": [], "newInterests": [], "y4Validation": [],
    })
    monkeypatch.setattr(copilot_report, "_run_quadrant", _fake_quadrant)
    session = _ready_session(qdb)
    script = dict(store.get_session(session["id"])["script"])
    script["y4Snapshot"] = {
        "reportId": 1, "careerInterests": "研究型", "abilityTendencies": "观察",
        "valuePreferences": "成长", "interests": [], "summary": "Y4 速览",
    }
    store.update_session_fields(session["id"], script=script)
    return store.get_session(session["id"])


def _inline_jobs_swallow(monkeypatch):
    """模拟子进程作业：作业失败只写状态，不影响启动端点的 200。"""
    def fake_launch(kind, payload):
        job_id, _args = jobs.new_copilot_job(kind, payload)
        try:
            jobs.run_copilot_job(job_id, kind, payload)
        except Exception:  # noqa: BLE001 - 子进程失败只体现在作业状态
            pass
        return job_id

    monkeypatch.setattr(jobs, "launch_copilot_job", fake_launch)


def _patch(client, session_id, revision, **body):
    return client.patch(f"/api/v2/copilot/sessions/{session_id}/phase",
                        json={"phase": 2, "revision": revision, **body})


# ---------------------------------------------------------------------------
# R1/R2 会话列表与创建
# ---------------------------------------------------------------------------
def test_r1_list_sessions_scope_and_shape(client, qdb, accounts):
    session = qdb.session()
    login_as(client, qdb)
    ok = client.get(f"/api/v2/students/{qdb.student_id}/copilot/sessions")
    body = ok.get_json()

    assert ok.status_code == 200
    assert list(body) == ["sessions"]
    assert body["sessions"][0]["id"] == session["id"]
    assert body["sessions"][0]["phase"] == 0

    login_as(client, qdb, advisor_name="Bob", display_name="Bob")
    assert client.get(
        f"/api/v2/students/{qdb.student_id}/copilot/sessions").status_code == 404

    login_as(client, qdb, role="advisor", advisor_name="Alice",
             display_name="Alice", user_id=accounts["advisor_summary"],
             detail_level="summary")
    restricted = client.get(f"/api/v2/students/{qdb.student_id}/copilot/sessions")
    assert restricted.status_code == 200
    assert restricted.get_json()["restricted"] is True
    assert restricted.get_json()["sessions"][0]["script"] == {}
    assert "interests" in restricted.get_json()["sessions"][0]

    login_as(client, qdb, role="viewer", advisor_name="", display_name="V",
             user_id=accounts["viewer_full"], detail_level="full")
    assert client.get(
        f"/api/v2/students/{qdb.student_id}/copilot/sessions").status_code == 200


def test_r2_create_session_requires_complete_y4(client, qdb, accounts):
    login_as(client, qdb)
    missing = client.post(f"/api/v2/students/{qdb.student_id}/copilot/sessions",
                          json={})
    assert missing.status_code == 409
    assert missing.get_json()["code"] == "needs_y4"

    qdb.add_y4()
    created = client.post(f"/api/v2/students/{qdb.student_id}/copilot/sessions",
                          json={})
    again = client.post(f"/api/v2/students/{qdb.student_id}/copilot/sessions",
                        json={})
    body = created.get_json()

    assert created.status_code == 201
    assert again.status_code == 200 and again.get_json()["existing"] is True
    assert body["session"]["student_id"] == qdb.student_id
    assert body["session"]["phase"] == 0 and body["session"]["revision"] == 1
    assert body["y4Snapshot"] and body["session"]["script"]["y4Snapshot"]
    assert body["session"]["meeting_at"]  # 默认会议时间已写入

    login_as(client, qdb, role="viewer", advisor_name="", display_name="V",
             user_id=accounts["viewer_full"], detail_level="full")
    blocked = client.post(f"/api/v2/students/{qdb.student_id}/copilot/sessions",
                          json={})
    assert blocked.status_code == 403


def test_r1_archived_session_hidden(client, qdb):
    session = qdb.session()
    store.update_session_fields(session["id"], status="ARCHIVED")
    login_as(client, qdb)

    assert client.get(
        f"/api/v2/students/{qdb.student_id}/copilot/sessions").get_json()["sessions"] == []
    assert client.get(f"/api/v2/copilot/sessions/{session['id']}").status_code == 404


def test_r2_reposting_session_rewrites_meeting_time(client, qdb):
    """再次“开始会谈”会走幂等分支，并把会议时间改回新的默认值（不递增修订号）。"""
    qdb.add_y4()
    login_as(client, qdb)
    created = client.post(f"/api/v2/students/{qdb.student_id}/copilot/sessions",
                          json={}).get_json()["session"]
    assert _patch(client, created["id"], created["revision"],
                  meetingAt="2026-11-01T09:30",
                  script={"talkingPoints": ["保留的提示"]}).status_code == 200
    before = store.get_session(created["id"])

    again = client.post(f"/api/v2/students/{qdb.student_id}/copilot/sessions",
                        json={}).get_json()
    after = store.get_session(created["id"])

    assert again["existing"] is True
    assert before["meeting_at"] == "2026-11-01T01:30:00Z"
    assert after["meeting_at"] != before["meeting_at"], "会议时间被默认值覆盖"
    assert after["revision"] == before["revision"], "覆盖未递增修订号"
    assert after["script"]["talkingPoints"] == ["保留的提示"]


# ---------------------------------------------------------------------------
# R3 会话详情
# ---------------------------------------------------------------------------
def test_r3_get_session_payload_and_phase_normalization(client, qdb):
    session = qdb.session(phase=6)
    login_as(client, qdb)
    response = client.get(f"/api/v2/copilot/sessions/{session['id']}")
    body = response.get_json()

    assert response.status_code == 200
    assert set(body) == {"session", "y4Snapshot", "lastEditor", "student",
                         "reportId", "report", "hasGeneratedReport",
                         "sourceFileNames", "projectsCurrent"}
    assert body["session"]["phase"] == 2, "旧的 0–6 阶段应归一化为三步"
    assert body["student"]["id"] == qdb.student_id
    assert body["reportId"] is None and body["hasGeneratedReport"] is False
    assert body["lastEditor"]["name"] == "Alice"

    login_as(client, qdb, advisor_name="Bob", display_name="Bob")
    assert client.get(
        f"/api/v2/copilot/sessions/{session['id']}").status_code == 404
    assert client.get("/api/v2/copilot/sessions/9999").status_code == 404


def test_r3_get_session_refreshes_stale_y4_snapshot(client, qdb):
    session = qdb.session()
    store.update_session_fields(session["id"], script={"y4Snapshot": {"reportId": -1}})
    qdb.add_y4()
    login_as(client, qdb)

    first = client.get(f"/api/v2/copilot/sessions/{session['id']}").get_json()
    stored = store.get_session(session["id"])

    assert first["y4Snapshot"]["reportId"] != -1
    assert stored["script"]["y4Snapshot"]["reportId"] == first["y4Snapshot"]["reportId"]
    assert stored["revision"] == session["revision"], "派生快照刷新不应递增修订号"


def test_r3_get_session_snapshot_refresh_can_drop_concurrent_save(client, qdb, monkeypatch):
    """GET 的派生快照回写没有修订号守卫：与并发的自动保存交错时会丢失后者。"""
    from growth_talk import y4_snapshot

    session = qdb.session()
    qdb.add_y4()
    login_as(client, qdb)
    real = y4_snapshot.latest_complete_y4
    fired = {"done": False}

    def hooked(student_id):
        report = real(student_id)
        if not fired["done"]:
            fired["done"] = True
            saved = client.patch(
                f"/api/v2/copilot/sessions/{session['id']}/phase",
                json={"phase": 1, "revision": session["revision"],
                      "script": {"talkingPoints": ["顾问刚保存的提示"]}})
            assert saved.status_code == 200
        return report

    monkeypatch.setattr(y4_snapshot, "latest_complete_y4", hooked)
    response = client.get(f"/api/v2/copilot/sessions/{session['id']}")
    assert response.status_code == 200

    stored = store.get_session(session["id"])
    assert stored["revision"] == session["revision"] + 1, "并发保存已推进修订号"
    assert stored["script"].get("talkingPoints") in (None, []), \
        "回写用旧副本覆盖了并发保存的话术"
    assert stored["script"]["y4Snapshot"]


# ---------------------------------------------------------------------------
# R4 阶段 / 话术 / 会议时间
# ---------------------------------------------------------------------------
def test_r4_phase_navigation_does_not_bump_revision(client, qdb):
    session = qdb.session()
    login_as(client, qdb)

    response = _patch(client, session["id"], session["revision"], phase=2)
    body = response.get_json()

    assert response.status_code == 200
    assert body["revision"] == session["revision"]
    assert body["result"]["status"] == "REVIEW"
    assert store.get_session(session["id"])["revision"] == session["revision"]


def test_r4_phase_content_bumps_revision_and_stores_meeting_at(client, qdb):
    session = qdb.session()
    login_as(client, qdb)

    response = _patch(client, session["id"], session["revision"], phase=1,
                      script={"talkingPoints": ["问 Y4"]},
                      meetingAt="2026-10-20T10:00")
    stored = store.get_session(session["id"])

    assert response.status_code == 200
    assert response.get_json()["revision"] == session["revision"] + 1
    assert stored["phase"] == 1
    assert stored["meeting_at"] == "2026-10-20T02:00:00Z", "无时区输入按上海时间换算"
    assert stored["script"]["talkingPoints"] == ["问 Y4"]


def test_r4_phase_rejects_bad_inputs_and_stale_revision(client, qdb):
    session = qdb.session()
    login_as(client, qdb)

    assert _patch(client, session["id"], session["revision"], phase=9).status_code == 400
    assert client.patch(f"/api/v2/copilot/sessions/{session['id']}/phase",
                        json={"phase": 1}).status_code == 400
    conflict = _patch(client, session["id"], session["revision"] + 3,
                      script={"talkingPoints": ["x"]})
    assert conflict.status_code == 409
    assert conflict.get_json()["error"] == "会谈已更新，请保留草稿并刷新确认"
    assert _patch(client, session["id"], session["revision"],
                  meetingAt="not-a-date", script={"talkingPoints": ["x"]}).status_code == 400
    assert store.get_session(session["id"])["script"].get("talkingPoints") in (None, [])
    assert _patch(client, session["id"], session["revision"],
                  ohase=1, script={"talkingPoints": ["x"]}).get_json()["revision"] == session["revision"] + 1


def test_r4_interest_review_requires_last_phase(client, qdb):
    session = _ready_session(qdb)
    supplement = store.latest_supplement(session["id"])
    store.save_supplement_analysis(supplement["id"], {
        "analysisVersion": "v1",
        "newInterests": [{"label": "游泳", "topicType": "interest",
                          "preferenceScore": 2, "competenceScore": 2,
                          "evidence": "周末游泳"}],
    }, "PENDING_REVIEW")
    login_as(client, qdb)
    row = store.get_session(session["id"])

    response = _patch(client, session["id"], row["revision"], phase=2,
                      interests=row["interests"],
                      interestReview={"analysisVersion": "v1",
                                      "items": {"0": {"decision": "exclude",
                                                      "interestId": None}}})

    assert response.status_code == 200
    saved = store.latest_supplement(session["id"])["analysis"]
    assert saved["interestReview"]["items"]["0"]["decision"] == "exclude"


# ---------------------------------------------------------------------------
# R5 兴趣草稿
# ---------------------------------------------------------------------------
def test_r5_interest_draft_saves_and_bumps_revision(client, qdb):
    session = _ready_session(qdb)
    login_as(client, qdb)
    row = store.get_session(session["id"])
    interests = [{"id": "i1", "label": "篮球", "topicType": "interest",
                  "preferenceScore": 3, "competenceScore": 3,
                  "note": "改过", "evidence": "每周训练篮球", "specialFocus": True}]

    response = client.patch(
        f"/api/v2/copilot/sessions/{session['id']}/interest-draft",
        json={"revision": row["revision"], "interests": interests})
    stored = store.get_session(session["id"])

    assert response.status_code == 200
    assert response.get_json()["revision"] == row["revision"] + 1
    assert stored["interests"][0]["note"] == "改过"
    assert stored["interests"][0]["specialFocus"] is True
    assert "interestBindings" in store.latest_supplement(session["id"])["analysis"]

    bad = client.patch(
        f"/api/v2/copilot/sessions/{session['id']}/interest-draft",
        json={"revision": stored["revision"], "interests": "nope"})
    assert bad.status_code == 400


# ---------------------------------------------------------------------------
# R6 资料上传
# ---------------------------------------------------------------------------
def test_r6_upload_source_replaces_meeting_and_supersedes(client, qdb):
    session = _ready_session(qdb)
    old_source = session["meeting_source_id"]
    login_as(client, qdb)
    row = store.get_session(session["id"])

    response = client.post(
        f"/api/v2/copilot/sessions/{session['id']}/sources",
        data={"kind": "MEETING", "revision": str(row["revision"]),
              "file": (io.BytesIO("顾问：继续观察。".encode()), "纪要.txt")})
    body = response.get_json()
    stored = store.get_session(session["id"])

    assert response.status_code == 201
    assert body["revision"] == row["revision"] + 1
    assert body["result"]["fileName"] == "纪要.txt"
    assert stored["meeting_source_id"] == body["result"]["sourceId"]
    assert store.get_source(old_source) is not None, "旧来源保留用于历史报告"
    assert store.latest_supplement(session["id"])["source_id"] == body["result"]["sourceId"]
    assert store.list_sources(qdb.student_id, "GROWTH_TALK")[0]["id"] == body["result"]["sourceId"]


def test_r6_upload_source_rejections_do_not_write(client, qdb, monkeypatch):
    session = _ready_session(qdb)
    login_as(client, qdb)
    row = store.get_session(session["id"])
    url = f"/api/v2/copilot/sessions/{session['id']}/sources"

    def post(**data):
        return client.post(url, data=data)

    cases = [
        (post(kind="MEETING", file=(io.BytesIO(b"x"), "a.txt")), 400),
        (post(kind="Y4", revision=str(row["revision"]),
              file=(io.BytesIO(b"x"), "a.txt")), 400),
        (post(kind="MEETING", revision=str(row["revision"]),
              file=(io.BytesIO(b"x"), "a.exe")), 400),
        (post(kind="MEETING", revision=str(row["revision"]),
              file=(io.BytesIO(b"%PDF-1.4 not really"), "a.pdf")), 422),
        (post(kind="MEETING", revision=str(row["revision"] + 5),
              file=(io.BytesIO(b"x"), "a.txt")), 409),
    ]
    for response, expected in cases:
        assert response.status_code == expected, response.get_json()

    monkeypatch.setattr("blueprints.copilot.MAX_UPLOAD_BYTES", 4)
    too_big = post(kind="MEETING", revision=str(row["revision"]),
                   file=(io.BytesIO(b"12345"), "a.txt"))
    assert too_big.status_code == 400
    assert store.get_session(session["id"])["revision"] == row["revision"]


# ---------------------------------------------------------------------------
# R7–R13 异步作业
# ---------------------------------------------------------------------------
def test_r7_r13_jobs_dispatch_and_results(client, qdb, ready, monkeypatch):
    session = ready
    login_as(client, qdb)
    url = f"/api/v2/copilot/sessions/{session['id']}"

    def call(path, expected_status, method="POST", **extra):
        row = store.get_session(session["id"])
        response = client.open(url + path, method=method,
                               json={"revision": row["revision"], **extra})
        assert response.status_code == expected_status, response.get_json()
        job_id = response.get_json()["jobId"]
        job = client.get(f"/api/v2/copilot/jobs/{job_id}").get_json()
        assert job["status"] == "done", job
        return job

    monkeypatch.setattr(copilot, "call_model", lambda prompt: {
        "questions": ["他为什么坚持训练？"], "scoreConflicts": [],
        "newInterests": [], "y4Validation": ["Y4 与会议一致"],
    })
    supplement = call("/supplement", 200)
    assert supplement["result"]["analysis"]["y4Validation"] == ["Y4 与会议一致"]

    monkeypatch.setattr(copilot, "call_model", lambda prompt: {
        "summary": "下次会谈继续记录训练过程，并约定一次可观察的小尝试，用一周的笔记核对兴趣是否稳定。"})
    steps = call("/next-steps", 200)
    assert steps["result"]["result"]["summary"].startswith("下次会谈继续记录训练")

    monkeypatch.setattr(copilot, "call_model",
                        lambda prompt: ["先看 Y4", "再问训练", "最后约定观察"])
    points = call("/talking-points", 200)
    assert points["result"]["points"] == ["先看 Y4", "再问训练", "最后约定观察"]

    def _project_row(index):
        return {
            "title": f"方案{index}", "interestAnchor": "投篮训练",
            "interestRefs": ["i1"], "evidenceQuotes": ["每周训练篮球"],
            "fitType": "observation_research", "domains": ["运动"],
            "coreQuestion": "为什么喜欢投篮？", "example": "记录训练感受",
            "journeySummary": "持续观察", "whyThisProject": "会议证据支持",
            "minimumViableProject": "一周记录", "likelyOutputs": ["训练日志"],
            "expansionPath": ["分析比赛"], "openQuestions": ["时间安排"],
        }

    monkeypatch.setattr(copilot, "call_model", lambda prompt: {
        "recommendations": [_project_row(1), _project_row(2)]})
    generated = call("/projects", 200)
    items = generated["result"]["batch"]["items"]
    assert len(items) == 2 and items[0]["status"] in ("draft", "needs_evidence")

    reviewed = call("/projects", 200, method="PATCH", items=[
        {**item, "status": "student_review" if index == 0 else "advisor_excluded"}
        for index, item in enumerate(items)])
    statuses = [item["status"] for item in reviewed["result"]["batch"]["items"]]
    assert statuses == ["student_review", "advisor_excluded"]

    prepared = call("/report-prepare", 200)
    assert prepared["result"]["runId"]


def test_r7_r13_job_errors_are_reported(client, qdb, ready, monkeypatch):
    _inline_jobs_swallow(monkeypatch)
    session = ready
    login_as(client, qdb)
    url = f"/api/v2/copilot/sessions/{session['id']}"

    row = store.get_session(session["id"])
    stale = client.post(url + "/supplement", json={"revision": row["revision"] + 2})
    assert stale.status_code == 409
    assert stale.get_json()["error"] == "会谈已更新，请保留草稿并刷新确认"

    def boom(_prompt):
        raise RuntimeError("provider down")

    monkeypatch.setattr(copilot, "call_model", boom)
    started = client.post(url + "/talking-points", json={"revision": row["revision"]})
    assert started.status_code == 200
    job = client.get(f"/api/v2/copilot/jobs/{started.get_json()['jobId']}").get_json()
    assert job["status"] == "error"
    assert "provider down" in job["message"]
    assert store.get_session(session["id"])["revision"] == row["revision"], "失败作业不写库"


def test_r13_job_status_pending_and_failed_shapes(client, qdb):
    login_as(client, qdb)
    jobs.write_copilot_job("auditjob1", status="queued", message="任务已排队",
                           kind="supplement", student_id=qdb.student_id,
                           advisor_id=qdb.alice_id)
    queued = client.get("/api/v2/copilot/jobs/auditjob1")
    assert queued.status_code == 200
    assert queued.get_json()["status"] == "queued"

    jobs.write_copilot_job("auditjob1", status="running", message="任务运行中",
                           kind="supplement", student_id=qdb.student_id,
                           advisor_id=qdb.alice_id)
    assert client.get("/api/v2/copilot/jobs/auditjob1").get_json()["status"] == "running"

    jobs.write_copilot_job("auditjob1", status="error", message="AI 服务不可用")
    failed = client.get("/api/v2/copilot/jobs/auditjob1").get_json()
    assert failed["status"] == "error" and failed["message"] == "AI 服务不可用"


def test_r13_job_status_is_scoped(client, qdb, ready, monkeypatch):
    _inline_jobs_swallow(monkeypatch)
    session = ready
    login_as(client, qdb)
    row = store.get_session(session["id"])
    started = client.post(f"/api/v2/copilot/sessions/{session['id']}/next-steps",
                          json={"revision": row["revision"]})
    job_id = started.get_json()["jobId"]

    login_as(client, qdb, advisor_name="Bob", display_name="Bob")
    assert client.get(f"/api/v2/copilot/jobs/{job_id}").status_code == 404
    assert client.get("/api/v2/copilot/jobs/..%2Fetc").status_code == 404
    assert client.get("/api/v2/copilot/jobs/nope").status_code == 404

    login_as(client, qdb, role="viewer", advisor_name="", display_name="V",
             user_id=_users(qdb)["viewer_full"], detail_level="full")
    assert client.get(f"/api/v2/copilot/jobs/{job_id}").status_code == 200


def test_r14_report_preview_and_confirm(client, qdb, ready):
    session = ready
    login_as(client, qdb)
    row = store.get_session(session["id"])

    preview = client.post(f"/api/v2/copilot/sessions/{session['id']}/report-preview",
                          json={"revision": row["revision"]})
    assert preview.status_code == 200
    body = preview.get_json()
    assert set(body) == {"draft", "preview", "missing"}
    assert body["preview"] is None, "尚未物化 run 时只有草稿"
    assert any(item["key"] == "interests" for item in body["missing"]) is False

    confirmed = client.post(f"/api/v2/copilot/sessions/{session['id']}/report-confirm",
                            json={"revision": row["revision"]})
    payload = confirmed.get_json()
    assert confirmed.status_code == 201
    assert set(payload["report"]) == {"id", "version", "confirmedAt", "confirmedBy"}
    assert payload["revision"] == row["revision"] + 2, "报告准备与确认各递增一次修订号"

    stored = store.get_session(session["id"])
    assert stored["status"] == "COMPLETED"
    assert stored["phase"] == 6, "记录层保留旧的阶段值"
    assert client.get(
        f"/api/v2/copilot/sessions/{session['id']}").get_json()["session"]["phase"] == 2

    again = client.post(f"/api/v2/copilot/sessions/{session['id']}/report-confirm",
                        json={"revision": stored["revision"]})
    assert again.status_code == 200
    assert again.get_json()["report"]["id"] == payload["report"]["id"]

    stale = client.post(f"/api/v2/copilot/sessions/{session['id']}/report-confirm",
                        json={"revision": stored["revision"] + 1})
    assert stale.status_code == 409
    assert stale.get_json()["error"] == "会谈已更新，请刷新后重试"


def test_r14_confirm_provider_failure_is_unmapped(client, qdb, monkeypatch):
    """确认报告会同步跑象限分析；AI 故障时没有错误映射，表现为 500。"""
    session = _ready_session(qdb)
    login_as(client, qdb)
    row = store.get_session(session["id"])

    def boom(*_args, **_kwargs):
        raise AnalysisError("AI 服务未配置（DASHSCOPE_API_KEY），请联系管理员")

    monkeypatch.setattr("growth_talk.runs._prepare_outputs", boom)
    client.application.config["TESTING"] = False
    try:
        response = client.post(
            f"/api/v2/copilot/sessions/{session['id']}/report-confirm",
            json={"revision": row["revision"]})
    finally:
        client.application.config["TESTING"] = True

    assert response.status_code == 500
    # 真实 app 的 500 处理器只回「500 服务异常」，不会带出 AI 服务错误信息。
    stored = store.get_session(session["id"])
    assert stored["revision"] == row["revision"] + 1, "handoff 已先行推进修订号"
    assert stored["phase"] == 6 and stored["status"] != "COMPLETED"


def test_r14_confirm_reports_missing_fields(client, qdb):
    session = qdb.session(phase=6)
    login_as(client, qdb)

    response = client.post(f"/api/v2/copilot/sessions/{session['id']}/report-confirm",
                           json={"revision": session["revision"]})
    body = response.get_json()

    assert response.status_code == 422
    assert "ok" not in body
    keys = {item["key"] for item in body["missing"]}
    assert {"interests", "min-interests", "summary"} <= keys
    assert "grade" not in keys, "该学生已有年级"
    assert store.get_session(session["id"])["status"] == "ACTIVE"


def test_r15_report_pdf_headers(client, qdb, ready, monkeypatch):
    session = ready
    login_as(client, qdb)
    row = store.get_session(session["id"])
    client.post(f"/api/v2/copilot/sessions/{session['id']}/report-prepare",
                json={"revision": row["revision"]})
    current = store.get_session(session["id"])
    preview = client.post(f"/api/v2/copilot/sessions/{session['id']}/report-preview",
                          json={"revision": current["revision"]}).get_json()

    stale = client.get(f"/api/v2/copilot/sessions/{session['id']}/report-pdf",
                       query_string={"revision": current["revision"],
                                     "fingerprint": "wrong"})
    assert stale.status_code == 409
    assert stale.get_json()["error"] == "报告内容已变化，请重新预览再下载"

    fresh = client.get(f"/api/v2/copilot/sessions/{session['id']}/report-pdf",
                       query_string={"revision": current["revision"],
                                     "fingerprint": preview["preview"]["fingerprint"]})
    assert fresh.status_code == 200, fresh.get_json()
    assert fresh.headers["Content-Type"].startswith("application/pdf")
    assert "first-touch-draft-{}.pdf".format(session["id"]) in fresh.headers["Content-Disposition"]
    assert "filename*=UTF-8''" in fresh.headers["Content-Disposition"]
    assert fresh.headers["Cache-Control"] == "no-store"
    assert fresh.headers["X-Content-Type-Options"] == "nosniff"
    assert fresh.data.startswith(b"%PDF")


def test_r15_report_pdf_accepts_explicit_meeting_time(client, qdb, ready, monkeypatch):
    """真实会话带会议时间与 Y4 校准：预览指纹在下载端点复核仍一致。"""
    session = ready
    login_as(client, qdb)
    row = store.get_session(session["id"])
    assert _patch(client, session["id"], row["revision"],
                  meetingAt="2026-10-20T10:00").status_code == 200
    current = store.get_session(session["id"])
    client.post(f"/api/v2/copilot/sessions/{session['id']}/report-prepare",
                json={"revision": current["revision"]})
    current = store.get_session(session["id"])
    preview = client.post(f"/api/v2/copilot/sessions/{session['id']}/report-preview",
                          json={"revision": current["revision"]}).get_json()

    response = client.get(f"/api/v2/copilot/sessions/{session['id']}/report-pdf",
                          query_string={"revision": current["revision"],
                                        "fingerprint": preview["preview"]["fingerprint"]})

    assert response.status_code == 200
    assert response.data.startswith(b"%PDF")


# ---------------------------------------------------------------------------
# R16–R20 页面
# ---------------------------------------------------------------------------
def test_r16_home_page_roles(client, qdb, accounts):
    qdb.add_y4()
    login_as(client, qdb)
    html = client.get("/first-touch")
    assert html.status_code == 200
    assert "First Touch" in html.get_data(as_text=True)

    login_as(client, qdb, role="advisor", advisor_name="Alice",
             display_name="Alice", user_id=accounts["advisor_summary"],
             detail_level="summary")
    restricted = client.get("/first-touch")
    assert restricted.status_code == 200
    assert "当前账号不能查看 First Touch 内容" in restricted.get_data(as_text=True)

    login_as(client, qdb, role="front", advisor_name="", display_name="F",
             user_id=accounts["front"])
    assert client.get("/first-touch").status_code == 403


def test_r17_chat_picker_redirects(client, qdb):
    login_as(client, qdb)
    response = client.get("/first-touch/copilot")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/first-touch")


def test_r18_chat_alias_redirects_to_workspace(client, qdb):
    login_as(client, qdb)
    ok = client.get(f"/first-touch/copilot/{qdb.student_id}")
    assert ok.status_code == 302
    assert ok.headers["Location"].endswith(f"/first-touch/students/{qdb.student_id}")

    login_as(client, qdb, advisor_name="Bob", display_name="Bob")
    assert client.get(f"/first-touch/copilot/{qdb.student_id}").status_code == 404


def test_r19_guide_page(client, qdb):
    login_as(client, qdb)
    response = client.get("/first-touch/guide")
    assert response.status_code == 200
    assert "使用指南" in response.get_data(as_text=True)


def test_r20_archive_admin_only(client, qdb, accounts):
    report_id = _confirmed_report(qdb)
    _as_admin(client, qdb, accounts)
    page = client.get(f"/first-touch/archive/{qdb.student_id}")
    assert page.status_code == 200
    assert "activity-hub.json" in page.get_data(as_text=True)

    login_as(client, qdb)
    assert client.get(f"/first-touch/archive/{qdb.student_id}").status_code == 403
    _as_viewer(client, qdb, accounts)
    assert client.get(f"/first-touch/archive/{qdb.student_id}").status_code == 403
    _as_admin(client, qdb, accounts)
    assert client.get("/first-touch/archive/9999").status_code == 404
    with Session(qdb.engine) as sess:
        actions = sess.execute(select(store.AuditLog.action)).scalars().all()
    assert "archive_viewed" in actions


def test_r21_workspace_page_context(client, qdb, accounts):
    session = qdb.session()
    login_as(client, qdb)
    page = client.get(f"/first-touch/students/{qdb.student_id}")
    html = page.get_data(as_text=True)

    assert page.status_code == 200
    assert f'"sessionId": {session["id"]}' in html or f'"sessionId":{session["id"]}' in html
    assert '"canStart": false' in html.replace('": ', '": ')

    qdb.add_y4()
    assert '"canStart": true' in client.get(
        f"/first-touch/students/{qdb.student_id}").get_data(as_text=True).replace('": ', '": ')

    login_as(client, qdb, advisor_name="Bob", display_name="Bob")
    assert client.get(f"/first-touch/students/{qdb.student_id}").status_code == 404
    login_as(client, qdb, role="advisor", advisor_name="Alice",
             display_name="Alice", user_id=accounts["advisor_summary"],
             detail_level="summary")
    assert client.get(f"/first-touch/students/{qdb.student_id}").status_code == 403


# ---------------------------------------------------------------------------
# R22–R24 聊天
# ---------------------------------------------------------------------------
def test_r22_list_chats(client, qdb, accounts):
    chat_id = store.create_chat(qdb.student_id, qdb.alice_id)
    store.add_chat_turn(chat_id, "问题", {"answer": "回答", "evidence": []},
                        "COMPLETE", student_id=qdb.student_id)
    login_as(client, qdb)
    body = client.get(f"/api/students/{qdb.student_id}/copilot/chats").get_json()

    assert list(body) == ["chats"]
    assert body["chats"][0]["chatId"] == chat_id
    assert body["chats"][0]["turnCount"] == 1
    login_as(client, qdb, advisor_name="Bob", display_name="Bob")
    assert client.get(f"/api/students/{qdb.student_id}/copilot/chats").status_code == 404


def test_r23_get_chat_scope(client, qdb):
    chat_id = store.create_chat(qdb.student_id, qdb.alice_id)
    store.add_chat_turn(chat_id, "问题", {"answer": "回答", "evidence": ["e"]},
                        "COMPLETE", student_id=qdb.student_id)
    login_as(client, qdb)
    body = client.get(f"/api/copilot/chats/{chat_id}").get_json()

    assert body["chat"]["studentId"] == qdb.student_id
    turn = body["chat"]["turns"][0]
    assert (turn["question"], turn["answer"], turn["evidence"], turn["status"]) == (
        "问题", "回答", ["e"], "COMPLETE")
    assert client.get("/api/copilot/chats/missing").status_code == 404
    login_as(client, qdb, advisor_name="Bob", display_name="Bob")
    assert client.get(f"/api/copilot/chats/{chat_id}").status_code == 404


def test_r24_delete_chat_scope_and_idempotency(client, qdb, accounts):
    chat_id = store.create_chat(qdb.student_id, qdb.alice_id)
    store.add_chat_turn(chat_id, "问题", {"answer": "回答"}, "COMPLETE",
                        student_id=qdb.student_id)
    login_as(client, qdb)
    first = client.delete(f"/api/copilot/chats/{chat_id}")
    second = client.delete(f"/api/copilot/chats/{chat_id}")

    assert first.status_code == 200 and first.get_json() == {"ok": True}
    assert second.status_code == 404

    other = store.create_chat(qdb.student_id, qdb.alice_id)
    store.add_chat_turn(other, "问题", {"answer": "回答"}, "COMPLETE",
                        student_id=qdb.student_id)
    _as_viewer(client, qdb, accounts)
    assert client.delete(f"/api/copilot/chats/{other}").status_code == 403


# ---------------------------------------------------------------------------
# R25/R26 助手
# ---------------------------------------------------------------------------
def test_r25_student_assistant_contract(client, qdb, monkeypatch):
    _inline_jobs(monkeypatch)
    monkeypatch.setattr(copilot, "call_model",
                        lambda _p: {"answer": "先确认兴趣。", "evidence": ["原文"]})
    login_as(client, qdb)

    response = client.post(f"/api/students/{qdb.student_id}/copilot/assistant",
                           json={"question": "怎么开始？"})
    body = response.get_json()

    assert response.status_code == 200
    assert body["status"] == "running" and body["chatId"]
    job = client.get(f"/api/v2/copilot/jobs/{body['jobId']}").get_json()
    assert job["status"] == "done"
    assert job["result"]["answer"] == "先确认兴趣。"
    turn = client.get(f"/api/copilot/chats/{body['chatId']}").get_json()["chat"]["turns"][0]
    assert turn["answer"] == "先确认兴趣。"

    too_long = client.post(f"/api/students/{qdb.student_id}/copilot/assistant",
                           json={"question": "问" * 1001})
    assert too_long.status_code == 400
    bad_history = client.post(f"/api/students/{qdb.student_id}/copilot/assistant",
                              json={"question": "问", "history": [{"question": "q",
                                                                   "answer": "a"}] * 7})
    assert bad_history.status_code == 400


def test_r25_assistant_rejects_foreign_chat(client, qdb, monkeypatch):
    _inline_jobs(monkeypatch)
    recreates = []
    other_chat = store.create_chat(qdb.other_student_id, qdb.bob_id)
    store.add_chat_turn(other_chat, "问题", {"answer": "回答"}, "COMPLETE",
                        student_id=qdb.other_student_id)
    login_as(client, qdb)

    response = client.post(f"/api/students/{qdb.student_id}/copilot/assistant",
                           json={"question": "问", "chatId": other_chat})

    assert response.status_code == 404
    assert response.get_json()["error"] == "对话不存在"


def test_r26_session_assistant_uses_session_chat(client, qdb, monkeypatch):
    _inline_jobs(monkeypatch)
    monkeypatch.setattr(copilot, "call_model",
                        lambda _p: {"answer": "看 Y4。", "evidence": []})
    session = qdb.session()
    login_as(client, qdb)
    body = client.post(f"/api/v2/copilot/sessions/{session['id']}/assistant",
                       json={"question": "先看什么？"}).get_json()

    assert body["chatId"]
    chats = client.get(f"/api/students/{qdb.student_id}/copilot/chats").get_json()["chats"]
    assert chats[0]["sessionId"] == session["id"]


# ---------------------------------------------------------------------------
# R27 Activity Hub 导出
# ---------------------------------------------------------------------------
def _confirmed_report(qdb) -> int:
    """写入一行已确认的 v1 报告，用于归档与 Activity Hub 导出。"""
    payload = {
        "schema": "first-touch.report.v1", "reportId": "1", "version": 1,
        "yuguoStudentId": "YG-1", "status": "CONFIRMED",
        "confirmedAt": "2026-10-01T00:00:00", "confirmedBy": {"id": "1", "name": "A"},
        "student": {"name": "林同学", "grade": "10", "school": "一中"},
        "meetingSummary": "摘要",
        "career": {"careerInterests": "研究型", "abilityTendencies": "观察",
                   "valuePreferences": "成长"},
        "interests": [
            {"id": "i1", "label": "篮球", "evidence": "每周训练",
             "preferenceScore": 3, "competenceScore": 2},
            {"id": "i2", "label": "数学", "evidence": "爱做题",
             "preferenceScore": 2, "competenceScore": 3, "topicType": "subject"},
            {"id": "i3", "label": "社团", "evidence": "组织活动",
             "preferenceScore": 2, "competenceScore": 2, "topicType": "social"},
        ],
        "narrative": "叙事", "suggestions": [], "sources": [],
        "promptVersions": {},
    }
    return _store_report(qdb, payload, version=1)


def _store_report(qdb, payload: dict, *, version: int, status: str = "CONFIRMED") -> int:
    source = store.create_source(qdb.student_id, "GROWTH_TALK", "GROWTH_TALK",
                                 "会谈", "原文", purpose="MEETING")
    with Session(qdb.engine) as sess:
        run = store.GtRun(student_id=qdb.student_id, source_id=source["id"],
                          version=version, revision=1, status="PENDING_REVIEW")
        sess.add(run)
        sess.flush()
        row = store.GtReport(student_id=qdb.student_id, run_id=run.id, version=version,
                             status=status, payload=json.dumps(payload, ensure_ascii=False),
                             confirmed_at="2026-10-01T00:00:00", confirmed_by="A")
        sess.add(row)
        sess.commit()
        return row.id


def test_r27_activity_hub_export_matches_schema(client, qdb, accounts):
    report_id = _confirmed_report(qdb)
    login_as(client, qdb)
    response = client.get(f"/api/first-touch/reports/{report_id}/activity-hub.json")

    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith("application/json")
    assert "attachment" in response.headers["Content-Disposition"]
    assert response.headers["Cache-Control"] == "no-store"
    profile = json.loads(response.data.decode("utf-8"))

    import jsonschema
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    jsonschema.validate(profile, schema)

    assert profile["firstTouchStudentId"] == str(qdb.student_id)
    assert profile["yuguoStudentId"] == "YG-1"
    items = profile["interestProfile"]["items"]
    assert [(item["label"], item["sourceType"], item["topicType"]) for item in items] == [
        ("篮球", "interest", "hobby"),
        ("数学", "subject", "subject"),
        ("社团", "interest", "hobby"),
    ]
    assert items[0]["preferenceScoreV2"] == 3
    assert items[0]["studentEvidence"] == ["每周训练"]

    _as_viewer(client, qdb, accounts)
    assert client.get(
        f"/api/first-touch/reports/{report_id}/activity-hub.json").status_code == 200
    login_as(client, qdb, advisor_name="Bob", display_name="Bob")
    assert client.get(
        f"/api/first-touch/reports/{report_id}/activity-hub.json").status_code == 404


def test_r27_activity_hub_rejects_unconfirmed_and_legacy(client, qdb):
    legacy_id = _confirmed_report(qdb)
    with Session(qdb.engine) as sess:
        legacy = sess.get(store.GtReport, legacy_id)
        legacy.payload = json.dumps({"schema": "first-touch.report.v0",
                                     "interests": []})
        sess.commit()
    draft_id = _store_report(qdb, {"schema": "first-touch.report.v1"},
                             version=2, status="DRAFT")
    login_as(client, qdb)

    assert client.get(
        f"/api/first-touch/reports/{legacy_id}/activity-hub.json").status_code == 409
    assert client.get(
        f"/api/first-touch/reports/{draft_id}/activity-hub.json").status_code == 409
    assert client.get(
        "/api/first-touch/reports/9999/activity-hub.json").status_code == 404


# ---------------------------------------------------------------------------
# 方法语义与账号闸
# ---------------------------------------------------------------------------
def test_methods_and_anonymous(client, qdb, monkeypatch):
    session = qdb.session()
    login_as(client, qdb)
    head = client.head(f"/api/v2/copilot/sessions/{session['id']}")
    options = client.options(f"/api/v2/copilot/sessions/{session['id']}")
    assert head.status_code == 200 and head.data == b""
    assert "GET" in options.headers["Allow"]

    assert client.delete(f"/api/v2/copilot/sessions/{session['id']}").status_code == 405

    monkeypatch.setattr(app_utils, "is_authenticated", lambda: False)
    anonymous = client.get(f"/api/v2/copilot/sessions/{session['id']}")
    page = client.get("/first-touch")
    assert anonymous.status_code == 401
    assert page.status_code == 302 and "/login?next=" in page.headers["Location"]


def test_summary_gate_covers_every_content_route(client, qdb, accounts):
    session = qdb.session()
    login_as(client, qdb, role="advisor", advisor_name="Alice",
             display_name="Alice", user_id=accounts["advisor_summary"],
             detail_level="summary")
    sid, session_id = qdb.student_id, session["id"]
    routes = [
        ("get", f"/api/v2/copilot/sessions/{session_id}"),
        ("patch", f"/api/v2/copilot/sessions/{session_id}/phase"),
        ("post", f"/api/v2/copilot/sessions/{session_id}/supplement"),
        ("post", f"/api/v2/copilot/sessions/{session_id}/report-preview"),
        ("get", f"/api/students/{sid}/copilot/chats"),
        ("post", f"/api/students/{sid}/copilot/assistant"),
        ("get", "/api/v2/copilot/jobs/abc"),
        ("get", "/api/first-touch/reports/1/activity-hub.json"),
        ("get", f"/first-touch/students/{sid}"),
        ("get", f"/first-touch/copilot/{sid}"),
        ("get", f"/first-touch/archive/{sid}"),
    ]
    for method, path in routes:
        response = getattr(client, method)(path, json={} if method != "get" else None)
        assert response.status_code == 403, (method, path, response.status_code)
