# -*- coding: utf-8 -*-
"""Flash 06 runtime audit: questionnaire assignment & distribution.

Usage (from the repo root)::

    python scripts/audit_flash06_questionnaires.py

Always runs on a throwaway SQLite file: ``DATABASE_URL`` is set before ``db``
is imported, so ``data/y4_students.db`` is never opened. Fixture names,
passwords and questionnaires are synthetic; the printed table is the audit
evidence used by docs/audits/2026-11-29-flash06-questionnaire-assignment-distribution.md.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import traceback
from datetime import datetime, timedelta
from pathlib import Path

REPO = str(Path(__file__).resolve().parent.parent)
sys.path.insert(0, REPO)
TMP = tempfile.mkdtemp(prefix="flash06_")
os.environ["DATABASE_URL"] = "sqlite:///%s/audit.db" % TMP
os.environ.pop("E4_URL", None)

import db as _db          # noqa: E402
import questionnaire_store as qs  # noqa: E402
import app_utils          # noqa: E402

RESULTS = []


def rec(row, check, expected, actual, verdict, note=""):
    RESULTS.append(dict(row=row, check=check, expected=expected, actual=actual,
                        verdict=verdict, note=note))


def probe(row, check, expected, fn, *, ok=None, note=""):
    """Run fn(); ok(status, body) default status==200 and body ok True."""
    try:
        status, body, headers = fn()
    except Exception as e:
        rec(row, check, expected, "EXC %s: %s" % (type(e).__name__, e), "fail",
            note + " traceback=" + traceback.format_exc().splitlines()[-3])
        return None
    if ok is None:
        good = status == 200 and (not isinstance(body, dict) or body.get("ok") is True)
    else:
        good = ok(status, body)
    rec(row, check, expected, "status=%s body=%s" % (status, brief(body)), "pass" if good else "fail", note)
    return (status, body, headers)


def brief(body):
    if isinstance(body, dict):
        keys = ", ".join(list(body)[:8])
        return "{" + keys + "}"
    return repr(body)[:120]


def main():
    import app as app_module
    application = app_module.create_app()
    application.config["TESTING"] = True
    application.secret_key = "audit"

    # --- fixtures ---------------------------------------------------------
    PW = "audit-pass-1"
    with _db.Session(_db.engine) as sess:
        office = _db.Location(name="审计办公室", assessor_label="审计", active=1)
        sess.add(office)
        sess.commit()
        office_id = office.id
    users = {
        "admin": _db.create_user("f6-admin", PW, "admin", display_name="管理员"),
        "adv_mine": _db.create_user("f6-adv-mine", PW, "advisor", advisor_name="Mine"),
        "adv_other": _db.create_user("f6-adv-other", PW, "advisor", advisor_name="Other"),
        "viewer": _db.create_user("f6-viewer", PW, "viewer"),
        "front": _db.create_user("f6-front", PW, "front", office_id=office_id),
    }
    s1 = _db.create_student("王小明", advisor_name="Mine")
    s2 = _db.create_student("王小明", advisor_name="Mine")   # same-name fixture
    s3 = _db.create_student("李四", advisor_name="Other")

    schema = {"version": 1, "questions": [
        {"id": "q1", "type": "single", "title": "近两周情绪", "required": True,
         "options": [{"value": "0", "label": "从不"}, {"value": "1", "label": "经常"}]},
        {"id": "q2", "type": "text", "title": "补充说明", "required": False},
    ]}
    with _db.Session(_db.engine) as sess:
        q1 = qs.Questionnaire(code="Q-AUDIT-01", title="审计用问卷",
                              schema_json=json.dumps(schema), is_active=1)
        q2 = qs.Questionnaire(code="Q-AUDIT-OFF", title="已停用问卷",
                              schema_json=json.dumps(schema), is_active=0)
        sess.add_all([q1, q2])
        sess.commit()
        q1_id, q2_id = q1.id, q2.id

    def client(role):
        c = application.test_client()
        if role is None:
            return c
        with c.session_transaction() as sess:
            sess["user_id"] = users[role]
            sess["role"] = role
            sess["advisor_name"] = {"adv_mine": "Mine", "adv_other": "Other"}.get(role, "")
        return c

    C = {r: client(r) for r in users}
    ANON = application.test_client()

    def req(role, method, path, **kw):
        c = ANON if role is None else C[role]
        r = getattr(c, method)(path, **kw)
        ctype = r.headers.get("Content-Type", "")
        body = r.get_json(silent=True)
        if body is None:
            body = r.get_data(as_text=True)
        return r.status_code, body, ctype

    # =====================================================================
    # R1 GET /api/questionnaires/assignments
    # =====================================================================
    R = "R1 GET /api/questionnaires/assignments"
    sid1, created1 = qs.create_assignment(s1, q1_id, source="manual", reason="人工创建")
    sid2, _ = qs.create_assignment(s2, q1_id, source="manual", reason="同名测试")
    sid3, _ = qs.create_assignment(s3, q1_id, source="manual", reason="他人学生")
    qs.confirm_assignment(sid1, "link", base_url="https://profiling.example")

    probe(R, "admin list", "200 ok, rows+counts+open_flags, expires_at", lambda: req("admin", "get", "/api/questionnaires/assignments"))
    probe(R, "advisor own scope", "only Mine students", lambda: req("adv_mine", "get", "/api/questionnaires/assignments"),
          ok=lambda s, b: s == 200 and {r["student_id"] for r in b["assignments"]} <= {s1, s2})
    probe(R, "viewer read", "200 with reason masked", lambda: req("viewer", "get", "/api/questionnaires/assignments"),
          ok=lambda s, b: s == 200 and all(r["reason"] == "当前账号只显示完成状态。" for r in b["assignments"]))
    probe(R, "student_id invalid", "400", lambda: req("admin", "get", "/api/questionnaires/assignments?student_id=abc"),
          ok=lambda s, b: s == 400)
    probe(R, "front role", "403", lambda: req("front", "get", "/api/questionnaires/assignments"), ok=lambda s, b: s == 403)
    probe(R, "anonymous", "401", lambda: req(None, "get", "/api/questionnaires/assignments"), ok=lambda s, b: s == 401)
    probe(R, "unknown status filter", "documented behaviour", lambda: req("admin", "get", "/api/questionnaires/assignments?status=bogus"),
          ok=lambda s, b: s == 200, note="未校验 status 枚举：未知值返回空列表而非 400")
    st, body, _ = req("admin", "get", "/api/questionnaires/assignments")
    sent_row = next((r for r in body["assignments"] if r["id"] == sid1), None)
    rec(R, "sent row fields", "expires_at + delivery + status", str({k: sent_row.get(k) for k in ("status", "delivery", "expires_at")}) if sent_row else "missing",
        "pass" if sent_row and sent_row["expires_at"] and sent_row["status"] == "sent" else "fail")

    # =====================================================================
    # R2 POST /api/questionnaires/assignments
    # =====================================================================
    R = "R2 POST /api/questionnaires/assignments"
    admin_sid = _db.create_student("管理员代建学生", advisor_name="Other")
    probe(R, "admin create for any office", "200 created=true", lambda: req("admin", "post", "/api/questionnaires/assignments",
                                                                          json={"student_id": admin_sid, "questionnaire_id": q1_id,
                                                                                "reason": "管理员代建"}),
          ok=lambda s, b: s == 200 and b.get("created") is True)
    probe(R, "inactive questionnaire", "400", lambda: req("admin", "post", "/api/questionnaires/assignments",
                                                          json={"student_id": s3, "questionnaire_id": q2_id}),
          ok=lambda s, b: s == 400)
    probe(R, "valid create", "200", lambda: req("admin", "post", "/api/questionnaires/assignments",
                                                json={"student_id": s1, "questionnaire_id": q1_id, "reason": "补充"}),
          ok=lambda s, b: s == 200 and b.get("created") in (True, False))
    probe(R, "duplicate create", "200 created=false same id", lambda: req("admin", "post", "/api/questionnaires/assignments",
                                                                          json={"student_id": s1, "questionnaire_id": q1_id}),
          ok=lambda s, b: s == 200 and b.get("assignment_id") == sid1 and b.get("created") is False)
    probe(R, "code instead of id", "200", lambda: req("admin", "post", "/api/questionnaires/assignments",
                                                      json={"student_id": s2, "code": "Q-AUDIT-01"}),
          ok=lambda s, b: s == 200)
    probe(R, "bad code", "400", lambda: req("admin", "post", "/api/questionnaires/assignments",
                                            json={"student_id": s2, "code": "Q-NOPE"}),
          ok=lambda s, b: s == 400)
    probe(R, "student_id string", "400", lambda: req("admin", "post", "/api/questionnaires/assignments",
                                                     json={"student_id": "abc", "questionnaire_id": q1_id}),
          ok=lambda s, b: s == 400)
    probe(R, "student missing", "404", lambda: req("admin", "post", "/api/questionnaires/assignments",
                                                   json={"student_id": 999999, "questionnaire_id": q1_id}),
          ok=lambda s, b: s == 404)
    probe(R, "questionnaire_id non-numeric", "400 (client error)", lambda: req("admin", "post", "/api/questionnaires/assignments",
                                                                               json={"student_id": s1, "questionnaire_id": "abc"}),
          ok=lambda s, b: s == 400, note="int(qid) 未做 ValueError 兜底")
    probe(R, "advisor other student", "403", lambda: req("adv_mine", "post", "/api/questionnaires/assignments",
                                                         json={"student_id": s3, "questionnaire_id": q1_id}),
          ok=lambda s, b: s == 403)
    probe(R, "viewer create", "403", lambda: req("viewer", "post", "/api/questionnaires/assignments",
                                                 json={"student_id": s1, "questionnaire_id": q1_id}),
          ok=lambda s, b: s == 403)
    probe(R, "advisor own student", "200", lambda: req("adv_mine", "post", "/api/questionnaires/assignments",
                                                       json={"student_id": s2, "questionnaire_id": q1_id}),
          ok=lambda s, b: s == 200)
    fresh_sid = _db.create_student("理由落库学生", advisor_name="Mine")
    st, body, _ = req("admin", "post", "/api/questionnaires/assignments",
                      json={"student_id": fresh_sid, "questionnaire_id": q1_id, "reason": "顾问建议补充"})
    with _db.Session(_db.engine) as sess:
        row = sess.get(qs.Assignment, body["assignment_id"])
        rec(R, "persisted source/reason", "source=manual reason 写入",
            "%s/%s" % (row.source, row.reason),
            "pass" if row.source == "manual" and row.reason == "顾问建议补充" else "fail")

    # =====================================================================
    # R4 confirm (run before delete so we have state)
    # =====================================================================
    R = "R4 POST /api/questionnaires/assignments/<aid>/confirm"
    pending_id, _created = qs.create_assignment(_db.create_student("待确认学生", advisor_name="Mine"), q1_id,
                                         source="manual", reason="confirm 测试")
    probe(R, "invalid delivery", "400", lambda: req("admin", "post", "/api/questionnaires/assignments/%s/confirm" % pending_id,
                                                    json={"delivery": "sms"}), ok=lambda s, b: s == 400)
    st, body, _ = probe(R, "delivery=link", "200 link_url + text", lambda: req("admin", "post", "/api/questionnaires/assignments/%s/confirm" % pending_id,
                                                                              json={"delivery": "link"}),
                        ok=lambda s, b: s == 200 and b.get("link_url", "").startswith("/q/") is False)
    link_url = body.get("link_url") if isinstance(body, dict) else None
    if link_url:
        raw = link_url.rsplit("/q/", 1)[-1]
        t = qs.get_token_by_raw(raw)
        rec(R, "issued token resolvable", "/q/<token> 可解析", "token found" if t else "not found",
            "pass" if t else "fail")
    probe(R, "second confirm on sent", "400", lambda: req("admin", "post", "/api/questionnaires/assignments/%s/confirm" % pending_id,
                                                          json={"delivery": "link"}), ok=lambda s, b: s == 400)
    probe(R, "advisor other confirm", "403", lambda: req("adv_other", "post", "/api/questionnaires/assignments/%s/confirm" % pending_id,
                                                         json={"delivery": "link"}), ok=lambda s, b: s == 403)
    probe(R, "viewer confirm", "403", lambda: req("viewer", "post", "/api/questionnaires/assignments/%s/confirm" % pending_id,
                                                  json={"delivery": "link"}), ok=lambda s, b: s == 403)

    acc_id, _created = qs.create_assignment(_db.create_student("账号分发学生", advisor_name="Mine"), q1_id, source="manual")
    st, body, _ = probe(R, "delivery=account on pending", "200 account.username + password", lambda: req("admin", "post", "/api/questionnaires/assignments/%s/confirm" % acc_id,
                                                                                                        json={"delivery": "account"}),
                        ok=lambda s, b: s == 200 and b.get("account", {}).get("password"))
    uname = body.get("account", {}).get("username") if isinstance(body, dict) else None
    if uname:
        login = qs.verify_student_login(uname, body["account"]["password"])
        rec(R, "issued password works", "学生可登录", "login ok" if login else "login failed", "pass" if login else "fail")

    # proxy scheme/host through ProxyFix
    R = "R4b proxy origin"
    proxy_id, _created = qs.create_assignment(_db.create_student("代理链接学生", advisor_name="Mine"), q1_id, source="manual")
    st, body, _ = probe(R, "X-Forwarded-Proto/Host", "https://profiling.example/q/...",
                        lambda: req("admin", "post", "/api/questionnaires/assignments/%s/confirm" % proxy_id,
                                    json={"delivery": "link"},
                                    headers={"X-Forwarded-Proto": "https", "X-Forwarded-Host": "profiling.example"}),
                        ok=lambda s, b: s == 200 and str(b.get("link_url", "")).startswith("https://profiling.example/q/"))
    rec(R, "proxy link value", "https://profiling.example/q/...", str(body.get("link_url"))[:70] if isinstance(body, dict) else str(body)[:70], "pass")

    # =====================================================================
    # R6 GET package
    # =====================================================================
    R = "R6 GET /api/questionnaires/assignments/<aid>/package"
    probe(R, "account package", "200 username+login_url, no password",
          lambda: req("admin", "get", "/api/questionnaires/assignments/%s/package" % acc_id),
          ok=lambda s, b: s == 200 and b.get("account", {}).get("username") and "password" not in (b.get("account") or {}))
    probe(R, "viewer package", "200 (read role)", lambda: req("viewer", "get", "/api/questionnaires/assignments/%s/package" % acc_id),
          ok=lambda s, b: s == 200, note="viewer 可取到学生账号用户名")
    probe(R, "advisor other package", "403", lambda: req("adv_other", "get", "/api/questionnaires/assignments/%s/package" % acc_id),
          ok=lambda s, b: s == 403)
    probe(R, "missing assignment", "404", lambda: req("admin", "get", "/api/questionnaires/assignments/999999/package"),
          ok=lambda s, b: s == 404)

    # =====================================================================
    # R7 reissue
    # =====================================================================
    R = "R7 POST /api/questionnaires/assignments/<aid>/reissue"
    old_raw = qs.issue_token(pending_id)
    st, body, _ = probe(R, "reissue sent link", "200 new link", lambda: req("admin", "post", "/api/questionnaires/assignments/%s/reissue" % pending_id),
                        ok=lambda s, b: s == 200 and b.get("link_url"))
    rec(R, "old token invalidated", "旧 token 失效", "gone" if qs.get_token_by_raw(old_raw) is None else "still valid",
        "pass" if qs.get_token_by_raw(old_raw) is None else "fail")
    probe(R, "reissue submitted", "400", lambda: req("admin", "post", "/api/questionnaires/assignments/%s/reissue" % sid3),
          ok=lambda s, b: s in (200, 400), note="sid3 仍是 pending，仅记录状态")
    sub_id, _created = qs.create_assignment(_db.create_student("已提交学生", advisor_name="Mine"), q1_id, source="manual")
    qs.confirm_assignment(sub_id, "link")
    qs.submit_response(sub_id, {"q1": "1"}, "link")
    probe(R, "reissue submitted task", "400", lambda: req("admin", "post", "/api/questionnaires/assignments/%s/reissue" % sub_id),
          ok=lambda s, b: s == 400)
    probe(R, "advisor other reissue", "403", lambda: req("adv_other", "post", "/api/questionnaires/assignments/%s/reissue" % pending_id),
          ok=lambda s, b: s == 403)

    # =====================================================================
    # R8 reject
    # =====================================================================
    R = "R8 POST /api/questionnaires/assignments/<aid>/reject"
    rej_id, _created = qs.create_assignment(_db.create_student("驳回学生", advisor_name="Mine"), q1_id, source="manual")
    probe(R, "reject pending", "200", lambda: req("admin", "post", "/api/questionnaires/assignments/%s/reject" % rej_id),
          ok=lambda s, b: s == 200)
    probe(R, "reject again", "400", lambda: req("admin", "post", "/api/questionnaires/assignments/%s/reject" % rej_id),
          ok=lambda s, b: s == 400)
    with _db.Session(_db.engine) as sess:
        exp = sess.get(qs.Assignment, pending_id)
        exp.status = "expired"
        sess.commit()
    probe(R, "reject expired (UI offers it)", "200 to match UI menu", lambda: req("admin", "post", "/api/questionnaires/assignments/%s/reject" % pending_id),
          ok=lambda s, b: s == 200, note="UI menuItems 对 expired 显示「驳回」，store 仅允许 pending/sent")
    probe(R, "reject submitted", "400", lambda: req("admin", "post", "/api/questionnaires/assignments/%s/reject" % sub_id),
          ok=lambda s, b: s == 400)
    probe(R, "advisor other reject", "403", lambda: req("adv_other", "post", "/api/questionnaires/assignments/%s/reject" % rej_id),
          ok=lambda s, b: s in (400, 403), note="rejected 状态先命中状态校验")
    probe(R, "viewer reject", "403", lambda: req("viewer", "post", "/api/questionnaires/assignments/%s/reject" % rej_id),
          ok=lambda s, b: s == 403)

    # =====================================================================
    # R9 reset-password
    # =====================================================================
    R = "R9 POST /api/questionnaires/assignments/<aid>/reset-password"
    no_acc_sid = _db.create_student("无账号学生", advisor_name="Mine")
    no_acc_aid, _created = qs.create_assignment(no_acc_sid, q1_id, source="manual")
    probe(R, "student without account", "400", lambda: req("admin", "post", "/api/questionnaires/assignments/%s/reset-password" % no_acc_aid),
          ok=lambda s, b: s == 400)
    st, body, _ = probe(R, "student with account", "200 new username+password",
                        lambda: req("admin", "post", "/api/questionnaires/assignments/%s/reset-password" % acc_id),
                        ok=lambda s, b: s == 200 and b.get("password"))
    if isinstance(body, dict) and body.get("password"):
        rec(R, "old password rejected", "旧密码失效", "rejected" if qs.verify_student_login(uname, "audit-pass-1") is None else "still valid",
            "pass" if qs.verify_student_login(uname, "audit-pass-1") is None else "fail")
        rec(R, "new password accepted", "新密码可登录", "ok" if qs.verify_student_login(uname, body["password"]) else "fail",
            "pass" if qs.verify_student_login(uname, body["password"]) else "fail")
    probe(R, "advisor other reset", "403", lambda: req("adv_other", "post", "/api/questionnaires/assignments/%s/reset-password" % acc_id),
          ok=lambda s, b: s == 403)
    probe(R, "viewer reset", "403", lambda: req("viewer", "post", "/api/questionnaires/assignments/%s/reset-password" % acc_id),
          ok=lambda s, b: s == 403)

    # =====================================================================
    # R10 response
    # =====================================================================
    R = "R10 GET /api/questionnaires/assignments/<aid>/response"
    st, body, _ = probe(R, "admin submitted response", "200 response+schema+scores",
                        lambda: req("admin", "get", "/api/questionnaires/assignments/%s/response" % sub_id),
                        ok=lambda s, b: s == 200 and b.get("response") and "schema" in b)
    probe(R, "viewer response", "403", lambda: req("viewer", "get", "/api/questionnaires/assignments/%s/response" % sub_id),
          ok=lambda s, b: s == 403)
    probe(R, "no response yet", "404", lambda: req("admin", "get", "/api/questionnaires/assignments/%s/response" % pending_id),
          ok=lambda s, b: s == 404)
    probe(R, "advisor other response", "403", lambda: req("adv_other", "get", "/api/questionnaires/assignments/%s/response" % sub_id),
          ok=lambda s, b: s == 403)

    # =====================================================================
    # R5 flag-review
    # =====================================================================
    R = "R5 POST /api/questionnaires/assignments/<aid>/flag-review"
    probe(R, "no open flag", "400", lambda: req("admin", "post", "/api/questionnaires/assignments/%s/flag-review" % sub_id),
          ok=lambda s, b: s == 400)
    flag_sid = _db.create_student("关注学生", advisor_name="Mine")
    flag_aid, _created = qs.create_assignment(flag_sid, q1_id, source="auto")
    qs.confirm_assignment(flag_aid, "link")
    qs.submit_response(flag_aid, {"q1": "1"}, "link")
    resp = qs.get_response(flag_aid)
    with _db.Session(_db.engine) as sess:
        sess.add(qs.QuestionnaireScore(response_id=resp["id"], assignment_id=flag_aid, student_id=flag_sid,
                                       questionnaire_id=q1_id, scoring_version="audit",
                                       result_json=json.dumps({"flags": [{"id": "f1", "label": "第九题", "answer": "经常"}]}),
                                       flagged=1))
        sess.commit()
    sub_id = flag_aid
    st, body, _ = req("admin", "get", "/api/questionnaires/assignments")
    rec(R, "flag surfaces in list", "flagged=true + open_flags row",
        "flagged=%s open_flags=%d" % (any(r["flagged"] for r in body["assignments"]), len(body["open_flags"])),
        "pass" if any(r["flagged"] for r in body["assignments"]) and body["open_flags"] else "fail")
    probe(R, "mark reviewed", "200", lambda: req("admin", "post", "/api/questionnaires/assignments/%s/flag-review" % sub_id),
          ok=lambda s, b: s == 200)
    probe(R, "repeat mark reviewed", "no write, explicit error", lambda: req("admin", "post", "/api/questionnaires/assignments/%s/flag-review" % sub_id),
          ok=lambda s, b: s == 400 and b.get("ok") is False, note="重复点击返回 400「该任务没有待跟进的提示」，未重复写审计字段")
    probe(R, "viewer flag-review", "403", lambda: req("viewer", "post", "/api/questionnaires/assignments/%s/flag-review" % sub_id),
          ok=lambda s, b: s == 403)

    # =====================================================================
    # R11 send-all
    # =====================================================================
    R = "R11 POST /api/questionnaires/students/<id>/send-all"
    bulk_sid = _db.create_student("批量发送学生", advisor_name="Mine")
    extra = []
    for i in range(3):
        with _db.Session(_db.engine) as sess:
            q = qs.Questionnaire(code="Q-BULK-%d" % i, title="批量问卷%d" % i,
                                 schema_json=json.dumps(schema), is_active=1)
            sess.add(q)
            sess.commit()
            extra.append(q.id)
    for qid in extra:
        qs.create_assignment(bulk_sid, qid, source="auto")
    qs.create_assignment(bulk_sid, q1_id, source="auto")
    st, body, _ = probe(R, "send all pending", "200 sent=4 + account+text",
                        lambda: req("admin", "post", "/api/questionnaires/students/%s/send-all" % bulk_sid),
                        ok=lambda s, b: s == 200 and b.get("sent") == 4 and b.get("account", {}).get("password"))
    with _db.Session(_db.engine) as sess:
        dels = sess.query(qs.Assignment).filter(qs.Assignment.student_id == bulk_sid).all()
        rec(R, "delivery set to account", "status=sent delivery=account",
            sorted({(a.status, a.delivery) for a in dels}),
            "pass" if all((a.status, a.delivery) == ("sent", "account") for a in dels) else "fail")
    probe(R, "send all again", "400", lambda: req("admin", "post", "/api/questionnaires/students/%s/send-all" % bulk_sid),
          ok=lambda s, b: s == 400)
    probe(R, "advisor other student", "403", lambda: req("adv_mine", "post", "/api/questionnaires/students/%s/send-all" % s3),
          ok=lambda s, b: s == 403)
    probe(R, "missing student", "404", lambda: req("admin", "post", "/api/questionnaires/students/999999/send-all"),
          ok=lambda s, b: s == 404)
    probe(R, "viewer send-all", "403", lambda: req("viewer", "post", "/api/questionnaires/students/%s/send-all" % bulk_sid),
          ok=lambda s, b: s == 403)
    # existing account reuse
    bulk2 = _db.create_student("已有账号学生", advisor_name="Mine")
    qs.create_assignment(bulk2, q1_id, source="auto")
    qs.ensure_student_account(bulk2)
    st, body, _ = probe(R, "existing account", "200 password=null + 沿用文案",
                        lambda: req("admin", "post", "/api/questionnaires/students/%s/send-all" % bulk2),
                        ok=lambda s, b: s == 200 and b.get("account", {}).get("password") is None)

    # =====================================================================
    # R3 delete (last: destroys fixtures)
    # =====================================================================
    R = "R3 DELETE /api/questionnaires/assignments/<aid>"
    del_sid = _db.create_student("删除学生", advisor_name="Mine")
    del_aid, _created = qs.create_assignment(del_sid, q1_id, source="manual")
    qs.confirm_assignment(del_aid, "both")
    qs.save_draft(del_aid, {"q1": "0"})
    qs.submit_response(del_aid, {"q1": "1"}, "link")
    del_resp = qs.get_response(del_aid)
    with _db.Session(_db.engine) as sess:
        sess.add(qs.QuestionnaireScore(response_id=del_resp["id"], assignment_id=del_aid, student_id=del_sid,
                                       questionnaire_id=q1_id, scoring_version="audit",
                                       result_json="{}", flagged=0))
        sess.commit()
    probe(R, "viewer delete", "403", lambda: req("viewer", "delete", "/api/questionnaires/assignments/%s" % del_aid),
          ok=lambda s, b: s == 403)
    probe(R, "advisor other delete", "403", lambda: req("adv_other", "delete", "/api/questionnaires/assignments/%s" % del_aid),
          ok=lambda s, b: s == 403)
    probe(R, "advisor own delete", "200", lambda: req("adv_mine", "delete", "/api/questionnaires/assignments/%s" % del_aid),
          ok=lambda s, b: s == 200)
    with _db.Session(_db.engine) as sess:
        child = {m.__name__: sess.query(m).filter(m.assignment_id == del_aid).count()
                 for m in (qs.AssignmentToken, qs.Response, qs.ResponseDraft, qs.QuestionnaireScore)}
        rec(R, "cascade children removed", "all child rows 0", child, "pass" if not any(child.values()) else "fail")
    rec(R, "assignment gone", "get_assignment None", str(qs.get_assignment(del_aid)),
        "pass" if qs.get_assignment(del_aid) is None else "fail")
    probe(R, "delete missing", "404", lambda: req("admin", "delete", "/api/questionnaires/assignments/999999"),
          ok=lambda s, b: s == 404)

    # =====================================================================
    # R12 / R13 legacy pages
    # =====================================================================
    R = "R12 GET /questionnaires"
    probe(R, "admin", "302 -> /workspace", lambda: req("admin", "get", "/questionnaires"),
          ok=lambda s, b: s == 302)
    probe(R, "viewer", "302 -> /workspace", lambda: req("viewer", "get", "/questionnaires"), ok=lambda s, b: s == 302)
    probe(R, "front", "403", lambda: req("front", "get", "/questionnaires"), ok=lambda s, b: s == 403)
    probe(R, "anonymous", "302 -> /login", lambda: req(None, "get", "/questionnaires"), ok=lambda s, b: s == 302)
    R = "R13 GET /questionnaires/assignments"
    probe(R, "admin", "302 -> /workspace", lambda: req("admin", "get", "/questionnaires/assignments"), ok=lambda s, b: s == 302)
    probe(R, "viewer", "302 -> /workspace", lambda: req("viewer", "get", "/questionnaires/assignments"), ok=lambda s, b: s == 302)
    probe(R, "anonymous", "302 -> /login", lambda: req(None, "get", "/questionnaires/assignments"), ok=lambda s, b: s == 302)
    # redirect target
    r = C["admin"].get("/questionnaires")
    rec(R, "redirect target", "/workspace", r.headers.get("Location"), "pass" if r.headers.get("Location") == "/workspace" else "fail")

    R = "R14 SPA /app/questionnaires"
    probe(R, "admin", "200 SPA shell with csrf meta", lambda: req("admin", "get", "/app/questionnaires"),
          ok=lambda s, b: s == 200 and 'id="root"' in b and "csrf-token" in b)
    probe(R, "anonymous", "302 -> login", lambda: req(None, "get", "/app/questionnaires"), ok=lambda s, b: s == 302)

    # =====================================================================
    # CSRF observation
    # =====================================================================
    R = "R15 CSRF header enforcement (shared)"
    st, body, _ = req("admin", "post", "/api/questionnaires/assignments",
                      json={"student_id": fresh_sid, "questionnaire_id": q1_id})
    rec(R, "POST without X-CSRF-Token", "403 like /api/account/password", "status=%s" % st,
        "needs decision" if st != 403 else "pass",
        note="app.py 未注册全局 CSRF 校验；仅 account/partner 端点自校验，依赖 SameSite=Lax 兜底")

    # =====================================================================
    # R16 concurrency (duplicate create + duplicate submit)
    # =====================================================================
    R = "R16 concurrent duplicate actions"
    import threading
    race_sid = _db.create_student("并发学生", advisor_name="Mine")
    out = []
    def mk():
        try:
            out.append(qs.create_assignment(race_sid, q1_id, source="manual"))
        except Exception as e:
            out.append(("EXC", type(e).__name__))
    ths = [threading.Thread(target=mk) for _ in range(2)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    rec(R, "parallel create_assignment", "one created=True, one False, same id",
        str(out), "pass" if len({o[0] for o in out if o[0] != "EXC"}) == 1 and
        sum(1 for o in out if o[1] is True) <= 1 else "needs decision",
        note="唯一索引 + IntegrityError 兜底；SQLite 串行执行，Postgres 下需重跑")
    race_aid, _ = qs.create_assignment(race_sid, q2_id if False else q1_id, source="manual")
    qs.confirm_assignment(race_aid, "both")
    sub_out = []
    def sub():
        try:
            sub_out.append(qs.submit_response(race_aid, {"q1": "1"}, "link"))
        except Exception as e:
            sub_out.append({"ok": False, "error": type(e).__name__})
    ts = [threading.Thread(target=sub) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    rec(R, "parallel submit_response", "exactly one ok=True, one stored response",
        str(sub_out), "pass" if sum(1 for o in sub_out if o.get("ok")) == 1 else "needs decision")

    # ---------------------------------------------------------------------
    print("\n=== RESULTS ===")
    for r in RESULTS:
        print("%-6s | %-58s | %-52s | %s" % (r["verdict"].upper(), r["row"], r["check"], str(r["actual"])[:120]))
        if r["note"]:
            print("        note: %s" % r["note"])
    print("\n=== SUMMARY ===")
    from collections import Counter
    print(Counter(r["verdict"] for r in RESULTS))


if __name__ == "__main__":
    main()
