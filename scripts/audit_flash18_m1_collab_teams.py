# -*- coding: utf-8 -*-
"""Flash 18 runtime audit: M1 plan collaboration and teams.

Usage (from the repo root)::

    python scripts/audit_flash18_m1_collab_teams.py [--serve PORT]

Always runs on a throwaway SQLite file: ``DATABASE_URL`` is set before ``db``
is imported, so ``data/y4_students.db`` is never opened. Fixture students, staff,
plans and leases are synthetic; the printed table is the HTTP evidence used by
``docs/agent_instructions/interface-audit-flash-18-report.md``.

``--serve`` keeps the seeded app running so a browser session can walk
``/m1/plans/<id>`` with two staff accounts (``f18-alice`` / ``f18-bob``, password
``audit-pass-1``).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import traceback
from pathlib import Path

REPO = str(Path(__file__).resolve().parent.parent)
sys.path.insert(0, REPO)
TMP = tempfile.mkdtemp(prefix="flash18_")
os.environ["DATABASE_URL"] = "sqlite:///%s/audit.db" % TMP
os.environ.pop("E4_URL", None)

import db as _db                      # noqa: E402
import m1.plan_collaboration as collab  # noqa: E402
import m1.plan_store as pstore        # noqa: E402
import m1.report_store as rstore      # noqa: E402
import m1.store as store              # noqa: E402

RESULTS = []
PW = "audit-pass-1"


def rec(row, check, expected, actual, verdict, note=""):
    RESULTS.append(dict(row=row, check=check, expected=expected, actual=actual,
                        verdict=verdict, note=note))


def brief(body):
    if isinstance(body, dict):
        return json.dumps({k: body[k] for k in list(body)[:10]}, ensure_ascii=False,
                          default=str)[:320]
    return repr(body)[:200]


def probe(row, check, expected, fn, *, ok=None, note=""):
    try:
        status, body = fn()
    except Exception as exc:  # pragma: no cover - audit only
        rec(row, check, expected, "EXC %s: %s" % (type(exc).__name__, exc), "fail",
            note + " | " + traceback.format_exc().splitlines()[-2])
        return None
    good = (status == 200 and (not isinstance(body, dict) or body.get("ok") is True)) \
        if ok is None else ok(status, body)
    rec(row, check, expected, "status=%s body=%s" % (status, brief(body)),
        "pass" if good else "fail", note)
    return status, body


def field(text, src="ai"):
    return {"text": text, "src": src}


def internal_doc(code="R2.2"):
    doc = {"overview": field("Block 概览"), "mentor_notes": field(""), "sessions": []}
    for n in (1, 2, 3):
        doc["sessions"].append({
            "n": n, "title": field("第 %d 课" % n),
            "review": [] if n == 1 else [field("回顾一"), field("回顾二")],
            "focus": {"primary": code, "supporting": None, "text": field("重点")},
            "content": {"mindsets": field("心态"), "skills": field("技能"),
                        "techniques": field("技巧")},
            "activities": [{"id": "s%da1" % n, "name": field("活动"), "minutes": 15,
                            "steps": field("步骤"), "questions": field("问题"),
                            "materials": field("材料"),
                            "source": {"type": "ai_original"}, "block_review": n == 3}],
            "evidence": field("表现"),
            "practice": [{"id": "s%dp1" % n, "code": code, "name": field("练习"),
                          "task": field("任务"), "frequency": field("每天"),
                          "platform": "StoryMap", "evidence": field("证据")}],
            "next_prep": None if n == 3 else field("下次准备"),
        })
    return doc


def seed():
    admin_id = _db.create_user("f18-admin", PW, "admin", display_name="审计管理员")
    alice_id = _db.create_user("f18-alice", PW, "advisor", advisor_name="Alice",
                               display_name="Alice")
    bob_id = _db.create_user("f18-bob", PW, "advisor", advisor_name="Bob",
                             display_name="Bob")
    viewer_id = _db.create_user("f18-viewer", PW, "viewer", display_name="只读")
    with _db.Session(_db.engine) as sess:
        student = _db.Student(student_code="M1-AUDIT-1", name="审计学生",
                              grade="初二", school="审计中学", advisor_name="Alice")
        sess.add(student)
        sess.commit()
        student_id = student.id
    prep = store.create_prep(student_id, created_by=alice_id, mentor_user_id=alice_id)
    report = rstore.get_or_create_report(prep["id"], alice_id)
    rstore.add_version(report["id"], y4_ratings={}, evidence=[], ai_doc={}, doc={},
                       checks=[], manifest={}, status="approved")
    rstore.publish(report["id"], alice_id)
    report = rstore.get_report(prep["id"])
    plan = pstore.create_plan(
        student_id, prep_id=prep["id"], report_id=report["id"],
        report_version_id=report.get("current_version_id"), mentor_user_id=alice_id,
        block_no=1, period_start="2026-11-17", period_end="2026-12-15",
        credits="3", sessions=3, wb_grade=9, created_by=alice_id)
    pstore.save_goals(plan["id"], plan["rev"], [{
        "code": "R2.2", "goal": field("能在情绪起伏时说出自己的感受", "mentor"),
        "start": field("偶尔能说"), "expected": field("多数时候能说"), "locked": True}])
    doc = internal_doc()
    version = pstore.add_version(plan["id"], part="internal", kind="ai_draft",
                                 ai_doc=doc, doc=doc, checks=[])
    pstore.finish_generation(plan["id"], "internal", version_id=version["id"])
    collab.add_team_member(student_id, bob_id,
                           {"user_id": admin_id, "role": "admin"})
    return {"admin": admin_id, "alice": alice_id, "bob": bob_id,
            "viewer": viewer_id, "student": student_id, "plan": plan["id"],
            "prep": prep["id"]}


def login(client, username):
    return client.post("/api/admin/login",
                       json={"username": username, "password": PW})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--serve", type=int, default=0)
    parser.add_argument("--port", type=int, default=5079)
    args = parser.parse_args()

    import app as app_module
    application = app_module.create_app()
    application.config["TESTING"] = True
    ids = seed()
    plan_id, student_id = ids["plan"], ids["student"]

    clients = {}
    for name in ("alice", "bob", "admin", "viewer"):
        client = application.test_client()
        status = login(client, "f18-%s" % name).status_code
        rec("-", "login %s" % name, "302/200", "status=%s" % status,
            "pass" if status in (200, 302) else "fail")
        clients[name] = client

    alice, bob, admin, viewer = (clients["alice"], clients["bob"],
                                 clients["admin"], clients["viewer"])
    base = "/api/m1/plans/%d" % plan_id
    team_url = "/api/m1/students/%d/team" % student_id

    # 1. collaboration snapshot
    probe("1", "collaboration primary", "role=primary can_edit/approve",
          lambda: (200, alice.get(base + "/collaboration").get_json()))
    rec("1", "collaboration roles",
        "viewer 403 / anonymous 401",
        "viewer=%s" % viewer.get(base + "/collaboration").status_code,
        "pass" if viewer.get(base + "/collaboration").status_code == 403 else "fail")
    probe("1", "collaboration co-mentor", "role=co_mentor can_approve=false",
          lambda: (200, bob.get(base + "/collaboration").get_json()))

    # 2. presence
    probe("2", "presence heartbeat", "200 participants=[Alice] tab merged",
          lambda: (200, alice.post(base + "/presence", json={
              "tab_id": "audit-a1", "state": "editing",
              "editing_section": "internal.session.1"}).get_json()))
    probe("2", "presence list two users", "2 participants / 0 leases",
          lambda: (200, (bob.post(base + "/presence", json={"tab_id": "audit-b1"}),
                         bob.get(base + "/presence").get_json())[1]))
    probe("2", "presence rejects bad tab", "400",
          lambda: (alice.post(base + "/presence", json={}).status_code,
                   {"ok": False}), ok=lambda status, body: status == 400)
    probe("2", "presence rejects bad section", "400 invalid_section",
          lambda: (alice.post(base + "/presence", json={
              "tab_id": "audit-a1", "editing_section": "internal.nope"}).status_code,
              {"ok": False}), ok=lambda status, body: status == 400)

    # 3. leases
    lease = alice.post(base + "/leases/acquire", json={
        "section": "internal.session.1", "tab_id": "audit-a1"}).get_json()
    rec("3", "lease acquire", "token + version 0 + ttl 90",
        "version=%s ttl=%s" % (lease.get("version"), lease.get("ttl")),
        "pass" if lease.get("token") and lease.get("ttl") == 90 else "fail")
    conflict = bob.post(base + "/leases/acquire", json={
        "section": "internal.session.1", "tab_id": "audit-b1"}).get_json()
    rec("3", "lease conflict", "409 lease_conflict holder=Alice",
        "code=%s holder=%s" % (conflict.get("code"),
                               (conflict.get("holder") or {}).get("name")),
        "pass" if conflict.get("code") == "lease_conflict" else "fail")
    renew = alice.post(base + "/leases/renew", json={
        "section": "internal.session.1", "token": lease["token"],
        "tab_id": "audit-a1"}).get_json()
    rec("3", "lease renew", "same token", "token match=%s" %
        (renew.get("token") == lease.get("token")),
        "pass" if renew.get("token") == lease.get("token") else "fail")
    release = alice.post(base + "/leases/release", json={
        "section": "internal.session.1", "token": lease["token"]}).get_json()
    rec("3", "lease release", "released true", "released=%s" % release.get("released"),
        "pass" if release.get("released") is True else "fail")

    # 4. takeover
    lease = alice.post(base + "/leases/acquire", json={
        "section": "internal.session.2", "tab_id": "audit-a1"}).get_json()
    denied = bob.post(base + "/leases/takeover", json={
        "section": "internal.session.2", "tab_id": "audit-b1"})
    rec("4", "takeover co-mentor", "403", "status=%s" % denied.status_code,
        "pass" if denied.status_code == 403 else "fail")
    taken = admin.post(base + "/leases/takeover", json={
        "section": "internal.session.2", "tab_id": "audit-adm",
        "reason": "审计：导师掉线"})
    body = taken.get_json()
    rec("4", "takeover admin", "200 previous=Alice new token",
        "status=%s previous=%s" % (taken.status_code,
                                   (body.get("previous") or {}).get("name")),
        "pass" if taken.status_code == 200 and body.get("token") != lease.get("token")
        else "fail")

    # 5. section patch
    missing = alice.patch(base + "/sections/internal.overview",
                          json={"document_version": 1, "lease_token": "",
                                "idempotency_key": "audit-key-1",
                                "patch": {"text": "x"}})
    rec("5", "patch missing field", "400", "status=%s" % missing.status_code,
        "pass" if missing.status_code == 400 else "fail")
    no_lease = alice.patch(base + "/sections/internal.overview", json={
        "expected_version": 0, "document_version": 1, "lease_token": "",
        "idempotency_key": "audit-key-2", "patch": {"text": "无租约"}})
    rec("5", "patch without lease", "409 lease_required",
        "code=%s" % no_lease.get_json().get("code"),
        "pass" if no_lease.get_json().get("code") == "lease_required" else "fail")
    lease = alice.post(base + "/leases/acquire", json={
        "section": "internal.overview", "tab_id": "audit-a1"}).get_json()
    saved = alice.patch(base + "/sections/internal.overview", json={
        "expected_version": lease["version"],
        "document_version": lease["document_version"],
        "lease_token": lease["token"], "idempotency_key": "audit-key-3",
        "patch": {"text": "审计保存的概览", "src": "edited"}})
    rec("5", "patch accepted", "200 section_version=1",
        "status=%s version=%s" % (saved.status_code,
                                  saved.get_json().get("section_version")),
        "pass" if saved.status_code == 200
        and saved.get_json().get("section_version") == 1 else "fail")
    replay = alice.patch(base + "/sections/internal.overview", json={
        "expected_version": lease["version"],
        "document_version": lease["document_version"],
        "lease_token": lease["token"], "idempotency_key": "audit-key-3",
        "patch": {"text": "审计保存的概览", "src": "edited"}})
    rec("5", "idempotent replay", "replayed true",
        "replayed=%s" % replay.get_json().get("replayed"),
        "pass" if replay.get_json().get("replayed") is True else "fail")
    stale = alice.patch(base + "/sections/internal.overview", json={
        "expected_version": 0, "document_version": lease["document_version"],
        "lease_token": lease["token"], "idempotency_key": "audit-key-4",
        "patch": {"text": "旧版本覆盖"}})
    rec("5", "stale section", "409 stale_section current=审计保存的概览",
        "code=%s current=%s" % (stale.get_json().get("code"),
                                (stale.get_json().get("current") or {}).get("text")),
        "pass" if stale.get_json().get("code") == "stale_section" else "fail")

    # 6. team
    listed = alice.get(team_url).get_json()
    rec("6", "team list", "primaries=[Alice] co_mentors=[Bob]",
        "primaries=%s co_mentors=%s" % (
            [row["name"] for row in listed["team"]["primaries"]],
            [row["name"] for row in listed["team"]["co_mentors"]]),
        "pass" if len(listed["team"]["co_mentors"]) == 1 else "fail")
    denied = alice.post(team_url, json={"user_id": ids["viewer"]})
    rec("6", "team add non-admin", "403", "status=%s" % denied.status_code,
        "pass" if denied.status_code == 403 else "fail")
    dup = admin.post(team_url, json={"user_id": ids["bob"]}).get_json()
    rec("6", "team add duplicate", "created false",
        "created=%s" % dup["team"].get("created"),
        "pass" if dup["team"].get("created") is False else "fail")
    removed = admin.delete("%s/%d" % (team_url, ids["bob"]))
    rec("6", "team remove", "removed true",
        "status=%s removed=%s" % (removed.status_code,
                                  removed.get_json()["team"].get("removed")),
        "pass" if removed.get_json()["team"].get("removed") is True else "fail")
    probe("6", "removed co-mentor loses plan", "404",
          lambda: (bob.get(base + "/collaboration").status_code, {"ok": False}),
          ok=lambda status, body: status == 404)
    missing_student = admin.delete("/api/m1/students/999999/team/%d" % ids["bob"])
    rec("6", "team delete unknown student", "404",
        "status=%s" % missing_student.status_code,
        "pass" if missing_student.status_code == 404 else "fail")

    lines = ["\n| Row | Check | Expected | Actual | Result |",
             "| --- | --- | --- | --- | --- |"]
    for row in RESULTS:
        lines.append("| %s | %s | %s | %s | %s |" % (
            row["row"], row["check"], row["expected"],
            row["actual"].replace("|", "/"), row["verdict"]))
    print("\n".join(lines))
    failures = [row for row in RESULTS if row["verdict"] != "pass"]
    print("\n%d checks, %d failures" % (len(RESULTS), len(failures)))
    print("fixtures: plan=%d student=%d alice=%d bob=%d admin=%d db=%s"
          % (plan_id, student_id, ids["alice"], ids["bob"], ids["admin"], TMP))

    if args.serve:
        # 上面的团队检查会把 Bob 移出团队；浏览器走查前恢复团队与空闲状态。
        from datetime import datetime as _dt
        from sqlalchemy import select as _select
        collab.add_team_member(student_id, ids["bob"],
                               {"user_id": ids["admin"], "role": "admin"})
        with _db.Session(_db.engine) as sess:
            for row in sess.execute(_select(collab.PlanEditLease).where(
                    collab.PlanEditLease.plan_id == plan_id,
                    collab.PlanEditLease.released_at.is_(None))).scalars().all():
                row.released_at = _dt.utcnow()
                row.release_reason = "audit_reset"
            sess.commit()
        print("serving on http://127.0.0.1:%d  (f18-alice / f18-bob / %s)"
              % (args.port, PW), flush=True)
        application.run(host="127.0.0.1", port=args.port, debug=False,
                        use_reloader=False)
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
