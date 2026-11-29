"""Flash 18 · M1 发展计划协作与团队：接口审计运行时验证。

覆盖 inventory Flash 18 的 10 条规则 / 11 个方法绑定：协作快照、在线状态、
编辑租约（取得/续期/释放/接管）、分段保存与学生团队。全部用两个独立登录
会话走查，只使用 fixture 数据。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

import app_utils
import db as _db
import m1.plan_collaboration as collab
import m1.plan_store as pstore
from test_m1_pipeline import _login
from test_m1_store import m1db  # noqa: F401  pytest fixture
from test_m1dp_api import _new_plan_with_version, plan_client  # noqa: F401


def _admin(db):
    return {"user_id": db.admin_id, "role": "admin", "advisor_name": "",
            "display_name": "Admin"}


def _client(base, user_id, role, name=""):
    client = base.application.test_client()
    _login(client, user_id, role, name)
    return client


def _alice(base, db):
    return _client(base, db.alice_id, "advisor", "Alice")


def _bob(base, db):
    return _client(base, db.bob_id, "advisor", "Bob")


def _admin_client(base, db):
    return _client(base, db.admin_id, "admin")


def _acquire(client, plan_id, section, tab="tab-a"):
    return client.post("/api/m1/plans/%d/leases/acquire" % plan_id,
                       json={"section": section, "tab_id": tab})


def _patch(client, plan_id, section, patch, lease, *, expected=None,
           document=None, key=None):
    if expected is None:
        expected = lease.get("version", 0)
    if document is None:
        document = lease.get("document_version", 1)
    return client.patch("/api/m1/plans/%d/sections/%s" % (plan_id, section),
                        json={"expected_version": expected,
                              "document_version": document,
                              "lease_token": lease["token"],
                              "idempotency_key": key or uuid.uuid4().hex,
                              "patch": patch})


# ---------------------------------------------------------------------------
# GET /api/m1/plans/<id>/collaboration
# ---------------------------------------------------------------------------
def test_collaboration_snapshot_contract_per_role(plan_client, m1db):
    plan, _doc = _new_plan_with_version(m1db)
    url = "/api/m1/plans/%d/collaboration" % plan["id"]

    primary = _alice(plan_client, m1db).get(url)
    assert primary.status_code == 200
    body = primary.get_json()
    assert body["ok"] is True
    assert set(body) >= {"document_version", "sections", "participants", "leases",
                         "server_time", "presence_ttl", "lease_ttl",
                         "poll_seconds", "permissions", "team"}
    perms = body["permissions"]
    assert perms["role"] == "primary"
    assert perms["can_view"] is True and perms["can_edit"] is True
    assert perms["can_approve"] is True and perms["can_manage_team"] is False
    assert body["presence_ttl"] == 60 and body["lease_ttl"] == 90
    assert body["poll_seconds"] == 15
    assert [row["user_id"] for row in body["team"]["primaries"]] == [m1db.alice_id]
    assert body["participants"] == [] and body["leases"] == []

    admin = _admin_client(plan_client, m1db).get(url).get_json()
    assert admin["permissions"]["role"] == "admin"
    assert admin["permissions"]["can_manage_team"] is True

    # 未加入团队的导师看不到计划，也不暴露计划是否存在。
    assert _bob(plan_client, m1db).get(url).status_code == 404

    collab.add_team_member(m1db.student_id, m1db.bob_id, _admin(m1db))
    co = _bob(plan_client, m1db).get(url)
    assert co.status_code == 200
    co_body = co.get_json()
    assert co_body["permissions"]["role"] == "co_mentor"
    assert co_body["permissions"]["can_edit"] is True
    assert co_body["permissions"]["can_approve"] is False
    assert co_body["permissions"]["can_manage_team"] is False
    assert [row["user_id"] for row in co_body["team"]["co_mentors"]] == [m1db.bob_id]


def test_collaboration_and_presence_require_staff_and_m1_access(plan_client, m1db,
                                                                monkeypatch):
    plan, _doc = _new_plan_with_version(m1db)
    collab_url = "/api/m1/plans/%d/collaboration" % plan["id"]
    presence_url = "/api/m1/plans/%d/presence" % plan["id"]

    # viewer 与 front 没有心有灵析权限。
    for role in ("viewer", "front"):
        client = _client(plan_client, m1db.viewer_id, role)
        assert client.get(collab_url).status_code == 403
        assert client.post(presence_url, json={"tab_id": "t"}).status_code == 403

    # 未登录：协作读写都应当 401。测试 fixture 默认 stub 了登录状态，这里恢复真实校验。
    monkeypatch.setattr(app_utils, "is_authenticated", app_utils._session_user_valid)
    anonymous = plan_client.application.test_client()
    assert anonymous.get(collab_url).status_code == 401
    assert anonymous.post(presence_url, json={"tab_id": "t"}).status_code == 401


# ---------------------------------------------------------------------------
# GET/POST /api/m1/plans/<id>/presence
# ---------------------------------------------------------------------------
def test_presence_two_sessions_tabs_and_validation(plan_client, m1db):
    plan, _doc = _new_plan_with_version(m1db)
    collab.add_team_member(m1db.student_id, m1db.bob_id, _admin(m1db))
    url = "/api/m1/plans/%d/presence" % plan["id"]
    alice, bob = _alice(plan_client, m1db), _bob(plan_client, m1db)

    first = alice.post(url, json={"tab_id": "tab-a", "state": "editing",
                                  "editing_section": "internal.session.2"})
    assert first.status_code == 200
    me = first.get_json()["participants"][0]
    assert me["user_id"] == m1db.alice_id and me["state"] == "editing"
    assert me["editing_section"] == "internal.session.2" and me["tabs"] == 1

    assert bob.post(url, json={"tab_id": "tab-b"}).status_code == 200
    both = bob.get(url).get_json()
    roles = {row["user_id"]: row["role"] for row in both["participants"]}
    assert roles == {m1db.alice_id: "primary", m1db.bob_id: "co_mentor"}

    # 同一账号第二个标签页：合并为一行，tabs=2。
    alice.post(url, json={"tab_id": "tab-a2", "state": "saving"})
    merged = [row for row in alice.get(url).get_json()["participants"]
              if row["user_id"] == m1db.alice_id]
    assert len(merged) == 1 and merged[0]["tabs"] == 2
    assert merged[0]["state"] == "saving"

    # 未知 state 回落 viewing；tab_id 与 editing_section 严格校验。
    fallback = alice.post(url, json={"tab_id": "tab-new", "state": "zzz"})
    assert fallback.status_code == 200
    with Session(m1db.engine) as sess:
        row = sess.execute(select(collab.PlanPresence).where(
            collab.PlanPresence.plan_id == plan["id"],
            collab.PlanPresence.tab_id == "tab-new")).scalars().first()
    assert row is not None and row.state == "viewing"
    assert alice.post(url, json={"state": "viewing"}).status_code == 400
    assert alice.post(url, json={"tab_id": "bad tab"}).status_code == 400
    assert alice.post(url, json={"tab_id": "tab-a", "state": 5}).status_code == 400
    bad_section = alice.post(url, json={"tab_id": "tab-a",
                                        "editing_section": "internal.nope"})
    assert bad_section.status_code == 400
    assert bad_section.get_json()["code"] == "invalid_section"

    # 快照里不出现租约 token 与账号凭据。
    lease = _acquire(alice, plan["id"], "internal.session.3").get_json()
    snapshot = alice.get(url).get_json()
    assert [row["section"] for row in snapshot["leases"]] == ["internal.session.3"]
    assert all("token" not in row for row in snapshot["leases"])
    assert "token" not in str(snapshot["participants"])
    assert lease["token"] not in str(snapshot)


# ---------------------------------------------------------------------------
# 编辑租约：acquire / renew / release / takeover
# ---------------------------------------------------------------------------
def test_lease_routes_conflict_renew_release_and_expiry(plan_client, m1db):
    plan, _doc = _new_plan_with_version(m1db)
    collab.add_team_member(m1db.student_id, m1db.bob_id, _admin(m1db))
    alice, bob = _alice(plan_client, m1db), _bob(plan_client, m1db)

    lease = _acquire(alice, plan["id"], "internal.session.1", tab="alice-tab")
    assert lease.status_code == 200
    data = lease.get_json()
    assert set(data) >= {"section", "user_id", "name", "token", "expires_at",
                         "expires_in", "ttl", "version", "document_version"}
    assert data["user_id"] == m1db.alice_id and data["version"] == 0
    assert data["ttl"] == 90 and data["expires_in"] == 90

    blocked = _acquire(bob, plan["id"], "internal.session.1", tab="bob-tab")
    assert blocked.status_code == 409
    assert blocked.get_json()["code"] == "lease_conflict"
    assert blocked.get_json()["reason"] == "held"
    assert blocked.get_json()["holder"]["user_id"] == m1db.alice_id

    # 同账号跨标签页复用同一 token。
    again = _acquire(alice, plan["id"], "internal.session.1", tab="alice-tab2")
    assert again.status_code == 200 and again.get_json()["token"] == data["token"]

    renew_url = "/api/m1/plans/%d/leases/renew" % plan["id"]
    wrong = bob.post(renew_url, json={"section": "internal.session.1",
                                      "token": data["token"], "tab_id": "bob-tab"})
    assert wrong.status_code == 409 and wrong.get_json()["reason"] == "token_invalid"
    renewed = alice.post(renew_url, json={"section": "internal.session.1",
                                          "token": data["token"],
                                          "tab_id": "alice-tab"})
    assert renewed.status_code == 200
    assert renewed.get_json()["token"] == data["token"]

    release_url = "/api/m1/plans/%d/leases/release" % plan["id"]
    assert bob.post(release_url, json={"section": "internal.session.1",
                                       "token": data["token"]}).status_code == 403
    released = alice.post(release_url, json={"section": "internal.session.1",
                                             "token": data["token"]})
    assert released.status_code == 200 and released.get_json()["released"] is True
    assert alice.post(release_url, json={"section": "internal.session.1",
                                         "token": data["token"]}).status_code == 200

    # 别人释放后可以取得；过期后旧 token 续期返回 expired，重新取得得到新 token。
    assert _acquire(bob, plan["id"], "internal.session.1", tab="bob-tab").status_code == 200
    with Session(m1db.engine) as sess:
        row = sess.execute(select(collab.PlanEditLease).where(
            collab.PlanEditLease.plan_id == plan["id"],
            collab.PlanEditLease.user_id == m1db.bob_id,
            collab.PlanEditLease.released_at.is_(None))).scalars().first()
        stale_token = row.token
        row.expires_at = datetime.utcnow() - timedelta(seconds=1)
        sess.commit()
    expired = bob.post(renew_url, json={"section": "internal.session.1",
                                        "token": stale_token, "tab_id": "bob-tab"})
    assert expired.status_code == 409 and expired.get_json()["reason"] == "expired"
    fresh = _acquire(bob, plan["id"], "internal.session.1", tab="bob-tab").get_json()
    assert fresh["token"] != stale_token

    assert _acquire(alice, plan["id"], "internal.unknown").status_code == 400


def test_lease_related_section_and_role_checks(plan_client, m1db):
    plan, _doc = _new_plan_with_version(m1db)
    admin = _admin_client(plan_client, m1db)
    alice, bob = _alice(plan_client, m1db), _bob(plan_client, m1db)

    # 未加入团队：取得编辑权与计划本身一样返回 404，不暴露计划存在。
    assert _acquire(bob, plan["id"], "internal.session.1").status_code == 404

    admin.post("/api/m1/students/%d/team" % m1db.student_id,
               json={"user_id": m1db.bob_id})
    assert _acquire(bob, plan["id"], "internal.session.1").status_code == 200

    _acquire(alice, plan["id"], "internal.session.1.activities")
    related = _acquire(alice, plan["id"], "internal.session.1.activity.s1a1")
    assert related.status_code == 409
    assert related.get_json()["reason"] == "related_section"
    assert related.get_json()["holder"]["user_id"] == m1db.alice_id

    # 只读账号（viewer）在路由层就被拒绝，拿不到 404 之外的信息。
    viewer = _client(plan_client, m1db.viewer_id, "viewer")
    assert _acquire(viewer, plan["id"], "internal.session.1").status_code == 403

    # 移除团队身份后，租约与写入同时失效。
    admin.delete("/api/m1/students/%d/team/%d" % (m1db.student_id, m1db.bob_id))
    assert _acquire(bob, plan["id"], "internal.session.2").status_code == 404


# ---------------------------------------------------------------------------
# POST /api/m1/plans/<id>/leases/takeover
# ---------------------------------------------------------------------------
def test_takeover_route_admin_only_and_audited(plan_client, m1db):
    plan, _doc = _new_plan_with_version(m1db)
    collab.add_team_member(m1db.student_id, m1db.bob_id, _admin(m1db))
    alice, bob = _alice(plan_client, m1db), _bob(plan_client, m1db)
    admin = _admin_client(plan_client, m1db)
    url = "/api/m1/plans/%d/leases/takeover" % plan["id"]
    lease = _acquire(alice, plan["id"], "internal.session.2").get_json()

    denied = bob.post(url, json={"section": "internal.session.2", "tab_id": "bob-tab"})
    assert denied.status_code == 403
    assert "接管" in denied.get_json()["error"]

    taken = admin.post(url, json={"section": "internal.session.2",
                                  "tab_id": "admin-tab",
                                  "reason": "导师掉线"})
    assert taken.status_code == 200, taken.get_json()
    body = taken.get_json()
    assert body["previous"]["user_id"] == m1db.alice_id
    assert body["token"] and body["token"] != lease["token"]

    # 旧 token 的写入被拒绝；管理员用新 token 可以写入。
    stale = _patch(alice, plan["id"], "internal.session.2",
                   {"title": {"text": "我还在写"}}, lease)
    assert stale.status_code == 409
    assert stale.get_json()["code"] == "lease_conflict"
    written = _patch(admin, plan["id"], "internal.session.2",
                     {"title": {"text": "管理员接管后保存"}}, body)
    assert written.status_code == 200, written.get_json()

    import growth_talk_store as gt
    with Session(m1db.engine) as sess:
        actions = [row.action for row in sess.execute(select(gt.AuditLog).where(
            gt.AuditLog.student_id == m1db.student_id)).scalars().all()]
    assert "m1.plan_lease_takeover" in actions

    assert admin.post(url, json={"section": "internal.nope",
                                 "tab_id": "admin-tab"}).status_code == 400


# ---------------------------------------------------------------------------
# PATCH /api/m1/plans/<id>/sections/<section>
# ---------------------------------------------------------------------------
def test_section_patch_requires_fields_and_lease(plan_client, m1db):
    plan, _doc = _new_plan_with_version(m1db)
    alice = _alice(plan_client, m1db)
    url = "/api/m1/plans/%d/sections/internal.overview" % plan["id"]

    no_lease = alice.patch(url, json={"expected_version": 0, "document_version": 1,
                                      "lease_token": "", "idempotency_key": uuid.uuid4().hex,
                                      "patch": {"text": "无租约"}})
    assert no_lease.status_code == 409
    assert no_lease.get_json()["code"] == "lease_required"

    lease = _acquire(alice, plan["id"], "internal.overview").get_json()
    for key in ("expected_version", "document_version", "lease_token",
                "idempotency_key"):
        body = {"expected_version": 0, "document_version": lease["document_version"],
                "lease_token": lease["token"], "idempotency_key": uuid.uuid4().hex,
                "patch": {"text": "缺字段"}}
        body.pop(key)
        missing = alice.patch(url, json=body)
        assert missing.status_code == 400, key
        assert key in missing.get_json()["error"]

    assert alice.patch(url, json={"expected_version": True,
                                  "document_version": lease["document_version"],
                                  "lease_token": lease["token"],
                                  "idempotency_key": uuid.uuid4().hex,
                                  "patch": {"text": "布尔版本"}}).status_code == 400
    assert alice.patch(url, json={"expected_version": 0,
                                  "document_version": lease["document_version"],
                                  "lease_token": lease["token"],
                                  "idempotency_key": "short",
                                  "patch": {"text": "短 key"}}).status_code == 400

    before = pstore.get_plan(plan["id"])
    assert alice.patch(url, json={"expected_version": 0,
                                  "document_version": lease["document_version"],
                                  "lease_token": lease["token"],
                                  "idempotency_key": uuid.uuid4().hex,
                                  "patch": {"unknown_field": "x"}}).status_code == 400
    after = pstore.get_plan(plan["id"])
    assert after["rev"] == before["rev"]

    ok = _patch(alice, plan["id"], "internal.overview",
                {"text": "新的概览", "src": "edited"}, lease)
    assert ok.status_code == 200, ok.get_json()
    saved = ok.get_json()
    assert saved["section_version"] == 1 and saved["replayed"] is False
    assert saved["section_value"]["text"] == "新的概览"
    assert saved["version_id"] and saved["plan"]["rev"] > before["rev"]

    assert alice.patch("/api/m1/plans/%d/sections/internal.document" % plan["id"],
                       json={"expected_version": 1,
                             "document_version": saved["document_version"],
                             "lease_token": lease["token"],
                             "idempotency_key": uuid.uuid4().hex,
                             "patch": {}}).status_code == 400


def test_section_patch_version_conflicts_keep_server_text(plan_client, m1db):
    plan, _doc = _new_plan_with_version(m1db)
    collab.add_team_member(m1db.student_id, m1db.bob_id, _admin(m1db))
    alice, bob = _alice(plan_client, m1db), _bob(plan_client, m1db)

    lease_a = _acquire(alice, plan["id"], "internal.session.2").get_json()
    key = uuid.uuid4().hex
    first = _patch(alice, plan["id"], "internal.session.2",
                   {"title": {"text": "Alice 存下的标题"}}, lease_a, key=key)
    assert first.status_code == 200
    replay = _patch(alice, plan["id"], "internal.session.2",
                    {"title": {"text": "Alice 存下的标题"}}, lease_a, key=key)
    assert replay.status_code == 200
    assert replay.get_json()["replayed"] is True
    assert replay.get_json()["section_version"] == first.get_json()["section_version"]
    assert replay.get_json()["rev"] == first.get_json()["rev"]

    conflict = _patch(alice, plan["id"], "internal.session.2",
                      {"title": {"text": "同一 key 的另一份内容"}}, lease_a, key=key)
    assert conflict.status_code == 409
    assert conflict.get_json()["code"] == "idempotency_conflict"

    alice.post("/api/m1/plans/%d/leases/release" % plan["id"],
               json={"section": "internal.session.2", "token": lease_a["token"]})
    lease_b = _acquire(bob, plan["id"], "internal.session.2").get_json()
    stale = _patch(bob, plan["id"], "internal.session.2",
                   {"title": {"text": "Bob 的旧副本"}}, lease_b, expected=0)
    assert stale.status_code == 409
    body = stale.get_json()
    assert body["code"] == "stale_section"
    assert body["current_version"] == 1
    assert body["current"]["title"]["text"] == "Alice 存下的标题"

    stale_doc = _patch(bob, plan["id"], "internal.session.2",
                       {"title": {"text": "Bob 的旧文档版本"}}, lease_b,
                       expected=1, document=0)
    assert stale_doc.status_code == 409
    assert stale_doc.get_json()["code"] == "stale_document"

    fixed = _patch(bob, plan["id"], "internal.session.2",
                   {"title": {"text": "Bob 对比后保存"}}, lease_b, expected=1)
    assert fixed.status_code == 200, fixed.get_json()
    doc = pstore.current_version(plan["id"], "internal")["doc"]
    assert doc["sessions"][1]["title"]["text"] == "Bob 对比后保存"


def test_patch_denied_without_edit_right_and_after_removal(plan_client, m1db):
    plan, _doc = _new_plan_with_version(m1db)
    bob = _bob(plan_client, m1db)
    url = "/api/m1/plans/%d/sections/internal.overview" % plan["id"]
    body = {"expected_version": 0, "document_version": 1, "lease_token": "",
            "idempotency_key": uuid.uuid4().hex, "patch": {"text": "越权"}}
    assert bob.patch(url, json=body).status_code == 404

    admin = _admin_client(plan_client, m1db)
    collab.add_team_member(m1db.student_id, m1db.bob_id, _admin(m1db))
    lease = _acquire(bob, plan["id"], "internal.overview").get_json()
    assert _patch(bob, plan["id"], "internal.overview",
                  {"text": "共同导师保存"}, lease).status_code == 200

    admin.delete("/api/m1/students/%d/team/%d" % (m1db.student_id, m1db.bob_id))
    removed = _patch(bob, plan["id"], "internal.overview",
                     {"text": "移除后保存"}, lease)
    assert removed.status_code == 404


# ---------------------------------------------------------------------------
# 学生团队：GET / POST / DELETE
# ---------------------------------------------------------------------------
def test_team_routes_contract_and_idempotency(plan_client, m1db):
    plan, _doc = _new_plan_with_version(m1db)
    admin = _admin_client(plan_client, m1db)
    alice, bob = _alice(plan_client, m1db), _bob(plan_client, m1db)
    url = "/api/m1/students/%d/team" % m1db.student_id

    listed = alice.get(url)
    assert listed.status_code == 200
    team = listed.get_json()["team"]
    assert team["student_id"] == m1db.student_id
    assert [row["user_id"] for row in team["primaries"]] == [m1db.alice_id]
    assert team["primaries"][0]["plan_ids"] == [plan["id"]]
    assert team["co_mentors"] == []

    # 看不到该学生的账号拿到 404；非管理员不能管理团队。
    assert bob.get(url).status_code == 404
    assert alice.post(url, json={"user_id": m1db.bob_id}).status_code == 403

    added = admin.post(url, json={"user_id": m1db.bob_id})
    assert added.status_code == 200
    assert added.get_json()["team"]["created"] is True
    again = admin.post(url, json={"user_id": m1db.bob_id})
    assert again.status_code == 200
    assert again.get_json()["team"]["created"] is False
    assert len(again.get_json()["team"]["co_mentors"]) == 1

    # 共同导师可见团队，但不能管理团队。
    bob_team = bob.get(url).get_json()["team"]
    assert [row["user_id"] for row in bob_team["co_mentors"]] == [m1db.bob_id]
    assert bob.post(url, json={"user_id": m1db.alice_id}).status_code == 403

    removed = admin.delete("/api/m1/students/%d/team/%d"
                           % (m1db.student_id, m1db.bob_id))
    assert removed.status_code == 200
    assert removed.get_json()["team"]["removed"] is True
    idempotent = admin.delete("/api/m1/students/%d/team/%d"
                              % (m1db.student_id, m1db.bob_id))
    assert idempotent.status_code == 200
    assert idempotent.get_json()["team"]["removed"] is False


def test_team_add_request_validation(plan_client, m1db):
    _new_plan_with_version(m1db)
    admin = _admin_client(plan_client, m1db)
    url = "/api/m1/students/%d/team" % m1db.student_id

    assert admin.post(url, json={}).status_code == 400
    assert admin.post(url, json={"user_id": "5"}).status_code == 400

    primary = admin.post(url, json={"user_id": m1db.alice_id})
    assert primary.status_code == 400
    assert primary.get_json()["code"] == "unknown_user"
    assert "负责导师" in primary.get_json()["error"]

    viewer = admin.post(url, json={"user_id": m1db.viewer_id})
    assert viewer.status_code == 400
    assert viewer.get_json()["code"] == "unknown_user"

    unknown = admin.post(url, json={"user_id": 999999})
    assert unknown.status_code == 400
    assert unknown.get_json()["code"] == "unknown_user"


def test_team_routes_unknown_student_semantics(plan_client, m1db):
    admin = _admin_client(plan_client, m1db)
    missing = 999999
    url = "/api/m1/students/%d/team" % missing
    assert admin.get(url).status_code == 404
    assert admin.post(url, json={"user_id": m1db.bob_id}).status_code == 404
    assert admin.delete("%s/%d" % (url, m1db.bob_id)).status_code == 404


# ---------------------------------------------------------------------------
# 双会话端到端：权限与状态一致
# ---------------------------------------------------------------------------
def test_two_session_journey_permissions_and_state(plan_client, m1db):
    plan, _doc = _new_plan_with_version(m1db)
    admin = _admin_client(plan_client, m1db)
    alice, bob = _alice(plan_client, m1db), _bob(plan_client, m1db)

    admin.post("/api/m1/students/%d/team" % m1db.student_id,
               json={"user_id": m1db.bob_id})

    # 两个会话各自编辑不同章节，互不覆盖，在线状态互相可见。
    lease_a = _acquire(alice, plan["id"], "internal.session.1", tab="alice-1").get_json()
    lease_b = _acquire(bob, plan["id"], "internal.session.2", tab="bob-1").get_json()
    alice.post("/api/m1/plans/%d/presence" % plan["id"],
               json={"tab_id": "alice-1", "state": "editing",
                     "editing_section": "internal.session.1"})
    bob.post("/api/m1/plans/%d/presence" % plan["id"],
             json={"tab_id": "bob-1", "state": "editing",
                   "editing_section": "internal.session.2"})

    assert _patch(alice, plan["id"], "internal.session.1",
                  {"title": {"text": "第一节 · Alice"}}, lease_a).status_code == 200
    assert _patch(bob, plan["id"], "internal.session.2",
                  {"title": {"text": "第二节 · Bob"}}, lease_b).status_code == 200
    snapshot = alice.get("/api/m1/plans/%d/presence" % plan["id"]).get_json()
    assert {row["user_id"] for row in snapshot["participants"]} == {
        m1db.alice_id, m1db.bob_id}
    assert {row["section"] for row in snapshot["leases"]} == {
        "internal.session.1", "internal.session.2"}

    # 批准在有人持有租约时被拒绝；两人都释放后由负责导师批准成功。
    approve_url = "/api/m1/plans/%d/approve" % plan["id"]
    current = pstore.get_plan(plan["id"])
    blocked = alice.post(approve_url, json={"rev": current["rev"]})
    assert blocked.status_code == 409
    assert blocked.get_json()["code"] == "lease_conflict"
    assert blocked.get_json()["reason"] == "active_edits"

    for client, lease in ((alice, lease_a), (bob, lease_b)):
        client.post("/api/m1/plans/%d/leases/release" % plan["id"],
                    json={"section": lease["section"], "token": lease["token"]})
    approved = alice.post(approve_url, json={"rev": pstore.get_plan(plan["id"])["rev"]})
    assert approved.status_code == 200, approved.get_json()

    # 批准后共同导师仍可读，但批准/重开/确认家长版只属于负责导师与管理员。
    assert bob.get("/api/m1/plans/%d" % plan["id"]).status_code == 200
    assert bob.post("/api/m1/plans/%d/reopen" % plan["id"],
                    json={"rev": pstore.get_plan(plan["id"])["rev"]}).status_code == 403
    assert bob.post("/api/m1/plans/%d/parent/confirm" % plan["id"],
                    json={"rev": pstore.get_plan(plan["id"])["rev"]}).status_code == 403


def test_page_state_flags_match_two_roles(plan_client, m1db):
    plan, _doc = _new_plan_with_version(m1db)
    collab.add_team_member(m1db.student_id, m1db.bob_id, _admin(m1db))
    page = "/m1/plans/%d" % plan["id"]

    bob_html = _bob(plan_client, m1db).get(page).get_data(as_text=True)
    assert 'data-can-edit="1"' in bob_html
    assert 'id="approveBtn"' not in bob_html
    assert "共同导师可以编辑，但批准和导出由负责导师或管理员完成。" in bob_html

    alice_html = _alice(plan_client, m1db).get(page).get_data(as_text=True)
    assert 'id="approveBtn"' in alice_html

    hub = _bob(plan_client, m1db).get("/api/m1/students/%d/overview"
                                      % m1db.student_id).get_json()
    assert hub["can_manage_team"] is False
    admin_hub = _admin_client(plan_client, m1db).get(
        "/api/m1/students/%d/overview" % m1db.student_id).get_json()
    assert admin_hub["can_manage_team"] is True
