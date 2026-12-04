"""学生蓝图：学生列表 / 360° 档案页 / 报告列表 / 重命名 / 删除。"""
from __future__ import annotations

import io
import json

from flask import Blueprint, abort, jsonify, render_template, request, session
from sqlalchemy import or_, select

import db as _db
from app_utils import (admin_required, login_required, page_login_required,
                       student_scoped, visible_student_filter, _advisor_scope,
                       can_see_full)
from pipeline import PROGRESS_STAGES, compute_progress, progress_stage_meta

bp = Blueprint("students", __name__)


def _reports_with_b3(student_id):
    """报告列表 + has_b3（与 Y4-2 路由同一规则）。"""
    import sys
    from app_utils import BASE_DIR
    new_iter = str(BASE_DIR / "new_iteration")
    if new_iter not in sys.path:
        sys.path.insert(0, new_iter)
    import render_y4_2
    out = []
    for r in _db.get_student_reports(student_id):
        info = _db.get_report_raw(r["id"])
        out.append({**r, "has_b3": render_y4_2.has_b3((info or {}).get("raw"))})
    return out


@bp.route("/students")
@page_login_required
def students_page():
    """学生列表页：随页注入阶段栏计数（与列表筛选同源，零 schema）。"""
    from pipeline import STAGES, compute_stages, stage_counts
    stages = compute_stages(_advisor_scope())
    initial = (request.args.get("stage") or "").strip()
    if initial not in [s["key"] for s in STAGES]:
        initial = ""
    return render_template(
        "students.html",
        nav_active="students",
        stage_meta=STAGES,
        stage_counts=stage_counts(stages),
        stage_total=len(stages),
        initial_stage=initial,
    )


@bp.route("/api/students")
@admin_required
def api_students():
    from pipeline import compute_stages
    advisor = _advisor_scope()
    stages = compute_stages(advisor)
    students = _db.get_students(advisor)
    full = can_see_full()
    for s in students:
        info = stages.get(s.get("id")) or {}
        s["stage"] = info.get("stage") or "ready"
        s["stage_days"] = info.get("days") or 0
        if not full:
            s["email"] = ""
            s["phone"] = ""
    stage = (request.args.get("stage") or "").strip()
    if stage:
        students = [s for s in students if s["stage"] == stage]
    return jsonify({"ok": True, "students": students})


@bp.route("/api/students/search")
@login_required
def api_student_search():
    """⌘K 命令面板的学生搜索（Agent H 08 5.4）：只读、登录可见、advisor 限名下。

    ``GET /api/students/search?q=<kw>``：按姓名 / 编号 / 学校模糊匹配，返回前 8 条
    精简字段（name / student_code / school / advisor_name）。
    """
    q = (request.args.get("q") or "").strip()
    if not q:
        return jsonify({"ok": True, "students": []})
    like = "%" + q + "%"
    stmt = (select(_db.Student)
            .where(or_(_db.Student.name.ilike(like),
                       _db.Student.student_code.ilike(like),
                       _db.Student.school.ilike(like)))
            .order_by(_db.Student.name.asc())
            .limit(8))
    stmt = visible_student_filter(stmt)
    with _db.Session(_db.engine) as sess:
        rows = sess.execute(stmt).all()
    return jsonify({"ok": True, "students": [
        {
            "name": row[0].name,
            "student_code": row[0].student_code or "",
            "school": row[0].school or "",
            "advisor_name": row[0].advisor_name or "",
        }
        for row in rows
    ]})


@bp.route("/api/students/<int:student_id>/reports")
@admin_required
@student_scoped
def api_student_reports(student_id):
    return jsonify({"ok": True, "reports": _reports_with_b3(student_id)})
@bp.route("/api/students/<int:student_id>", methods=["PUT"])
@admin_required
@student_scoped
def api_rename_student(student_id):
    """更新学生档案字段（姓名/学校/顾问，均可选，至少提供一项）。"""
    data = request.get_json(silent=True) or {}
    updates = {}
    if "name" in data:
        new_name = (data.get("name") or "").strip()
        if not new_name:
            return jsonify({"ok": False, "error": "姓名不能为空"}), 400
        updates["name"] = new_name
    if "school" in data:
        updates["school"] = (data.get("school") or "").strip()
    if "advisor_name" in data:
        updates["advisor_name"] = (data.get("advisor_name") or "").strip()
    if not updates:
        return jsonify({"ok": False, "error": "未提供任何修改字段"}), 400
    sess = _db.Session(_db.engine)
    try:
        student = sess.get(_db.Student, student_id)
        if not student:
            return jsonify({"ok": False, "error": "学生不存在"}), 404
        for k, v in updates.items():
            setattr(student, k, v)
        sess.commit()
        return jsonify({"ok": True, "student": {
            "id": student.id, "name": student.name,
            "grade": student.grade, "gender": student.gender,
            "school": student.school, "advisor_name": student.advisor_name
        }})
    except Exception as e:
        sess.rollback()
        return jsonify({"ok": False, "error": str(e)}), 500
    finally:
        sess.close()


@bp.route("/api/students/<int:student_id>", methods=["DELETE"])
@admin_required
@student_scoped
def api_delete_student(student_id):
    try:
        _db.delete_student(student_id)
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


# ---------------------------------------------------------------------------
# 学生 360° 档案页（spec 5.3 / Agent D 5.1）
#
# 页面路由 + 六个按 tab 懒加载的只读 JSON 端点。所有端点都复用同一套权限校验
# （admin 全见 / advisor 限名下 / viewer 只读），不只在页面路由拦截。
# ---------------------------------------------------------------------------
def _scoped_student(code):
    """按 code 取学生档案并做 advisor 归属校验。

    返回 ``(student, error)``：``error`` 为 ``(message, http_status)`` 或 None。
    """
    st = _db.get_student_by_code(code)
    if not st:
        return None, ("学生不存在", 404)
    scope = _advisor_scope()
    if scope is not None:
        if (st.get("advisor_name") or "") != scope:
            return None, ("无权访问该学生", 403)
    return st, None


def _group_indicators(schema):
    """按 data_points 的分组规则对 schema_124 分组；空组跳过，保持组顺序。"""
    try:
        import data_points as _dp
        rules = list(_dp._GROUP_RULES)
        resolve = _dp._resolve_group
    except Exception:
        rules, resolve = [], (lambda _c: "其他")
    names = [name for _lo, _hi, name in rules]
    buckets: dict = {}
    for it in schema or []:
        code = str(it.get("code") or "")
        buckets.setdefault(resolve(code), []).append({
            "code": code,
            "label": it.get("label") or "",
            "value": it.get("value"),
            "source_pdf": it.get("source_pdf") or "",
        })
    ordered = [n for n in names if buckets.get(n)]
    ordered += [n for n in buckets if n not in ordered]
    return [{"name": n, "items": buckets[n]} for n in ordered]


def _student_progress_context(student_id):
    """360° 页头部：该生**生命周期进度** + 「下一步建议」卡数据。

    零 schema；阶段走 ``pipeline.compute_progress()``（不是待办优先级的
    ``compute_stages()``），建议卡的数据从既有只读查询复用。
    """
    from datetime import datetime

    info = compute_progress(student_id) or {}
    key = info.get("stage") or "ready"
    meta = progress_stage_meta(key)
    suggestion = None

    if key == "report":
        suggestion = {
            "text": "测评后上传 PDF 生成报告",
            "action_kind": "link", "action_label": "去生成报告", "action_href": "/generate",
        }
    elif key == "minutes":
        suggestion = {
            "text": "可补充会议纪要，也可直接处理问卷",
            "action_kind": "link", "action_label": "去写会议纪要",
            "action_href": "/app/minutes?student_id=%s" % student_id,
        }
    elif key == "pending_approval":
        n = 0
        try:
            import questionnaire_store as _qs
            n = len([a for a in _qs.list_assignments_for_student(student_id)
                     if a.get("status") == "pending"])
        except Exception:
            n = 0
        suggestion = {
            "text": f"有 {n} 份问卷待确认" if n else "有问卷任务待确认",
            "action_kind": "link", "action_label": "去确认", "action_href": "/workspace",
        }
    elif key == "awaiting_student":
        row = None
        expired = False
        try:
            import questionnaire_store as _qs
            rows = [a for a in _qs.list_assignments_for_student(student_id)
                    if a.get("status") == "sent"]
            row = rows[0] if rows else None
            if row:
                exp = _qs.token_expiry_map([row["id"]]).get(row["id"])
                if exp:
                    expired = exp < datetime.utcnow().isoformat()
        except Exception:
            row = None
        suggestion = {
            "text": ("等待学生完成《%s》" % (row.get("questionnaire_title") or "问卷"))
                    if row else "等待学生完成问卷",
            "action_kind": "package", "action_label": "分发信息",
            "assignment_id": (row.get("id") if row else None),
            "expired": bool(expired),
        }
    elif key == "booked":
        latest = None
        try:
            bs = [b for b in _db.get_bookings() if b.get("student_id") == student_id]
            bs.sort(key=lambda b: (b.get("appointment_time") or ""), reverse=True)
            latest = bs[0] if bs else None
        except Exception:
            latest = None
        suggestion = {
            "text": ("已预约 %s，测评后上传 PDF" % (latest.get("appointment_time") or "—"))
                    if latest else "已预约，测评后上传 PDF",
            "action_kind": "link", "action_label": "去生成报告", "action_href": "/generate",
        }
    # ready → 不显示下一步建议卡

    # 「发起问卷任务」只在没有活动问卷（pending/sent）或学生已就绪时，作为次要操作出现，
    # 避免与当前阶段主按钮重复。
    has_active_assignment = False
    try:
        import questionnaire_store as _qs
        has_active_assignment = any(
            a.get("status") in ("pending", "sent")
            for a in _qs.list_assignments_for_student(student_id)
        )
    except Exception:
        has_active_assignment = False

    return {
        "stage": key,
        "label": meta["label"],
        "days": info.get("days") or 0,
        "since_label": info.get("since_label") or "",
        "suggestion": suggestion,
        "six_am": info.get("six_am"),
        "show_create_task": key == "ready" or not has_active_assignment,
    }


def _first_touch_context(student_id, restricted=False):
    """学生 360 的 First Touch 卡片：能否开始、当前步骤、兴趣与已确认报告。"""
    import growth_talk_store as gt_store
    from growth_talk import y4_snapshot

    complete_y4 = y4_snapshot.latest_complete_y4(student_id)
    sessions = gt_store.list_sessions(student_id)
    session = sessions[0] if sessions else None

    raw_reports = [report for report in gt_store.list_reports(student_id)
                   if report.get("status") == "CONFIRMED"]
    reports = [{
        "id": report.get("id"),
        "version": report.get("version"),
        "confirmedAt": report.get("confirmed_at") or "",
        "confirmedBy": report.get("confirmed_by") or "",
    } for report in raw_reports]

    def _score(item, *keys):
        for key in keys:
            value = item.get(key)
            if value is None or value == "":
                continue
            try:
                return int(value)
            except (TypeError, ValueError):
                continue
        return None

    scored = []
    pending = 0
    for item in (session or {}).get("interests") or []:
        if not isinstance(item, dict):
            continue
        preference = _score(item, "preferenceScore", "preference_score")
        competence = _score(item, "competenceScore", "competence_score")
        if preference is None or competence is None:
            pending += 1
            continue
        scored.append({
            "label": str(item.get("label") or ""),
            "preferenceScore": preference,
            "competenceScore": competence,
            "specialFocus": bool(item.get("specialFocus")
                                 or item.get("special_focus")),
            "_rank": preference + competence,
        })

    # 按「喜欢 + 擅长」取前 6 项；同分保持原始顺序，特别关注置顶。
    top = sorted(scored, key=lambda entry: entry["_rank"], reverse=True)[:6]
    top = ([entry for entry in top if entry["specialFocus"]]
           + [entry for entry in top if not entry["specialFocus"]])
    interests = [{key: value for key, value in entry.items() if key != "_rank"}
                 for entry in top]

    run_id = (session or {}).get("run_id")
    confirmed_for_run = bool(run_id) and any(
        report.get("run_id") == run_id for report in raw_reports)
    completed = bool(session) and (
        session.get("status") == "COMPLETED" or confirmed_for_run)

    can_start = complete_y4 is not None
    if not can_start:
        status = "needs_y4"
    elif session is None:
        status = "not_started"
    elif completed:
        status = "completed"
    else:
        status = "in_progress"

    if restricted:
        # 概要账号：只留状态与日期，不给兴趣、评分、报告版本与会谈入口。
        confirmed_dates = sorted(r["confirmedAt"] for r in reports
                                 if r["confirmedAt"])
        return {
            "status": status,
            "step": session.get("phase") if session else None,
            "canStart": can_start,
            "sessionId": None,
            "interests": [],
            "scoredCount": 0,
            "pendingCount": 0,
            "reports": [],
            "restricted": True,
            "updatedAt": (session or {}).get("updated_at") or "",
            "confirmedAt": confirmed_dates[-1] if confirmed_dates else "",
        }

    return {
        "status": status,
        "step": session.get("phase") if session else None,
        "canStart": can_start,
        "sessionId": session.get("id") if session else None,
        "interests": interests,
        "scoredCount": len(scored),
        "pendingCount": pending,
        "reports": reports,
        "updatedAt": (session or {}).get("updated_at") or "",
    }


def _questionnaire_scores(student_id):
    """档案页的问卷分数（每份问卷最近一次）；问卷模块不可用时返回空。"""
    try:
        import questionnaire_store as _qs
        return _qs.list_student_scores(student_id)
    except Exception:
        return []


def _questionnaire_flags(student_id):
    try:
        import questionnaire_store as _qs
        return _qs.list_open_flags(student_id=student_id)
    except Exception:
        return []


@bp.route("/students/<code>")
@page_login_required
def student_360(code):
    st, err = _scoped_student(code)
    if err:
        abort(err[1])
    full = can_see_full()
    return render_template(
        "student_360.html",
        nav_active="students",
        profile=st if full else {**st, "email": "", "phone": ""},
        can_write=session.get("role") != "viewer",
        is_admin=session.get("role") == "admin",
        stage=_student_progress_context(st["id"]),
        stage_meta=PROGRESS_STAGES,
        first_touch=_first_touch_context(st["id"], restricted=not full),
        questionnaire_flags=_questionnaire_flags(st["id"]) if full else [],
    )


@bp.route("/students/<code>/api/profile")
@page_login_required
def api_student_profile(code):
    st, err = _scoped_student(code)
    if err:
        return jsonify({"ok": False, "error": err[0]}), err[1]
    scores = _questionnaire_scores(st["id"]) if can_see_full() else []
    latest = _db.get_latest_report_raw(st["id"])
    if not latest:
        return jsonify({"ok": True, "report": None, "groups": [], "total": 0,
                        "questionnaire_scores": scores})
    schema = (latest.get("data") or {}).get("schema_124") or []
    return jsonify({
        "ok": True,
        "report": {"id": latest["report_id"], "report_date": latest["report_date"]},
        "groups": _group_indicators(schema),
        "total": len(schema),
        "questionnaire_scores": scores,
    })


@bp.route("/students/<code>/api/reports")
@page_login_required
def api_student_reports_by_code(code):
    st, err = _scoped_student(code)
    if err:
        return jsonify({"ok": False, "error": err[0]}), err[1]
    return jsonify({"ok": True, "reports": _reports_with_b3(st["id"])})


@bp.route("/students/<code>/api/questionnaires")
@page_login_required
def api_student_questionnaires(code):
    st, err = _scoped_student(code)
    if err:
        return jsonify({"ok": False, "error": err[0]}), err[1]
    try:
        import questionnaire_store as _qs
        rows = _qs.list_assignments_for_student(st["id"])
    except Exception:
        # C 包未落地：返回空态而非报错（打桩契约）
        return jsonify({"ok": True, "enabled": False, "assignments": []})
    full = can_see_full()
    scores = _qs.scores_for_assignments(
        [a["id"] for a in rows if a.get("status") == "submitted"]) if full else {}
    # 档案页「问卷」行显示分发渠道与链接有效期（与工作台账同口径）
    expiries = _qs.token_expiry_map([a["id"] for a in rows
                                     if a.get("status") in ("sent", "expired")])
    out = []
    for a in rows:
        answers = None
        if full and a.get("status") == "submitted":
            try:
                answers = (_qs.get_response(a["id"]) or {}).get("answers")
            except Exception:
                answers = None
        out.append({
            "id": a.get("id"),
            "questionnaire_title": a.get("questionnaire_title") or "",
            "questionnaire_code": a.get("questionnaire_code") or "",
            "status": a.get("status") or "",
            "source": a.get("source") or "",
            "reason": (a.get("reason") or "") if full else "",
            "delivery": a.get("delivery") or "",
            "created_at": a.get("created_at"),
            "confirmed_at": a.get("confirmed_at"),
            "expires_at": expiries.get(a.get("id")) or "",
            "submitted_at": a.get("submitted_at"),
            "answers": answers,
            "scores": scores.get(a.get("id")),
        })
    payload = {"ok": True, "enabled": True, "assignments": out}
    if not full:
        payload["restricted"] = True
    return jsonify(payload)


@bp.route("/students/<code>/api/bookings")
@page_login_required
def api_student_bookings(code):
    st, err = _scoped_student(code)
    if err:
        return jsonify({"ok": False, "error": err[0]}), err[1]
    rows = [b for b in _db.get_bookings() if b.get("student_id") == st["id"]]
    if not can_see_full():
        for b in rows:
            b["student_email"] = ""
            b["student_phone"] = ""
    return jsonify({"ok": True, "bookings": rows})


@bp.route("/students/<code>/api/minutes")
@page_login_required
def api_student_minutes_by_code(code):
    st, err = _scoped_student(code)
    if err:
        return jsonify({"ok": False, "error": err[0]}), err[1]
    if not can_see_full():
        return jsonify({"ok": True, "minutes": [], "restricted": True})
    out = []
    for r in _db.get_minutes_by_student(st["id"]):
        full = _db.get_minutes(r["id"]) or {}
        out.append({**r, "minutes_text": full.get("minutes_text") or ""})
    return jsonify({"ok": True, "minutes": out})


@bp.route("/students/<code>/api/six-am")
@page_login_required
def api_student_six_am(code):
    st, err = _scoped_student(code)
    if err:
        return jsonify({"ok": False, "error": err[0]}), err[1]
    out = []
    for r in _db.get_six_am_profiles_by_student(st["id"]):
        try:
            prof = json.loads(r.get("profile_json") or "{}")
        except Exception:
            prof = {}
        out.append({
            "id": r["id"],
            "report_id": r["report_id"],
            "version": r["version"],
            "created_at": r["created_at"],
            "profile": prof,
        })
    return jsonify({"ok": True, "profiles": out})


# ---------------------------------------------------------------------------
# 6AM PDF 成品（任务 N）：按学生、报告轮次与档案版本保存的独立导出链路。
# 与 Y4 完全分离：不读写 Y4 成品、版本选择或取件路由。
# ---------------------------------------------------------------------------
def _six_am_pdf_root():
    """6AM PDF 存储根目录；测试可用 SIX_AM_PDF_DIR 指向临时目录。"""
    import os
    from pathlib import Path
    from app_utils import DATA_DIR
    env = os.environ.get("SIX_AM_PDF_DIR")
    return Path(env) if env else (DATA_DIR / "six_am_pdfs")


def _six_am_profile_row(st, profile_id):
    """取该学生名下的 6AM 档案；不存在或跨学生一律 None（对外按 404）。"""
    row = _db.get_six_am_profile(int(profile_id))
    if not row or row.get("student_id") != st["id"]:
        return None
    return row


def _six_am_profile_json(row):
    try:
        return json.loads(row.get("profile_json") or "{}")
    except Exception:
        return {}


def _six_am_pdf_item(st, row):
    from six_am import pdf_store
    prof = _six_am_profile_json(row)
    return pdf_store.status(
        _six_am_pdf_root(), st["id"], row["id"], prof,
        version=row.get("version"), report_id=row.get("report_id"),
        created_at=row.get("created_at"))


@bp.route("/students/<code>/api/six-am/pdf-status")
@page_login_required
def api_six_am_pdf_status(code):
    st, err = _scoped_student(code)
    if err:
        return jsonify({"ok": False, "error": err[0]}), err[1]
    dates = {r["id"]: r.get("report_date") for r in _db.get_student_reports(st["id"])}
    items = []
    for r in _db.get_six_am_profiles_by_student(st["id"]):
        item = _six_am_pdf_item(st, r)
        item["report_date"] = dates.get(r.get("report_id"))
        items.append(item)
    response = jsonify({"ok": True, "items": items})
    response.headers["Cache-Control"] = "no-store"
    return response


@bp.route("/students/<code>/api/six-am/<int:profile_id>/pdf", methods=["POST"])
@admin_required
def api_six_am_pdf_generate(code, profile_id):
    """生成或重试该档案版本的 PDF。已就绪时直接复用，不重复生成。"""
    from six_am import pdf_store
    st, err = _scoped_student(code)
    if err:
        return jsonify({"ok": False, "error": err[0]}), err[1]
    row = _six_am_profile_row(st, profile_id)
    if not row:
        return jsonify({"ok": False, "error": "6AM 档案不存在"}), 404
    prof = _six_am_profile_json(row)
    item = pdf_store.generate(
        _six_am_pdf_root(), st["id"], row["id"], prof,
        student=prof.get("student") or {"name": st.get("name") or "", "grade": st.get("grade") or ""},
        version=row.get("version"), report_id=row.get("report_id"),
        created_at=row.get("created_at"))
    return jsonify({"ok": True, "item": item})


@bp.route("/students/<code>/api/six-am/<int:profile_id>/pdf/file")
@page_login_required
def api_six_am_pdf_file(code, profile_id):
    """预览（默认 inline）或下载（?download=1）已生成的 6AM PDF；不触发生成。"""
    from flask import send_file
    from urllib.parse import quote
    from six_am import pdf_store
    st, err = _scoped_student(code)
    if err:
        return jsonify({"ok": False, "error": err[0]}), err[1]
    row = _six_am_profile_row(st, profile_id)
    if not row:
        return jsonify({"ok": False, "error": "6AM 档案不存在"}), 404
    prof = _six_am_profile_json(row)
    item = pdf_store.status(
        _six_am_pdf_root(), st["id"], row["id"], prof,
        version=row.get("version"), report_id=row.get("report_id"),
        created_at=row.get("created_at"))
    if item["state"] == "stale":
        return jsonify({"ok": False, "error": "档案已更新，请重新生成 PDF", "state": "stale"}), 409
    if item["state"] != "ready":
        return jsonify({"ok": False, "error": "PDF 尚未生成", "state": item["state"]}), 404
    blob = pdf_store.read_artifact(_six_am_pdf_root(), st["id"], row["id"])
    if blob is None:
        return jsonify({"ok": False, "error": "PDF 尚未生成", "state": "missing"}), 404
    name = pdf_store.pdf_filename(st.get("name") or "", row.get("version"))
    download = request.args.get("download") == "1"
    r = send_file(io.BytesIO(blob), mimetype="application/pdf",
                  as_attachment=download, download_name=name)
    disp = "attachment" if download else "inline"
    r.headers["Content-Disposition"] = "%s; filename*=UTF-8''%s" % (disp, quote(name))
    r.headers["Cache-Control"] = "no-store"
    return r


# ---------------------------------------------------------------------------
# Y4 单文件上传（S4-U1）：逐份上传 A2/B3/B4/B6，读取后合并进学生当前 Y4 记录。
# 任务进队列由后台 worker 依次执行（不再有 409）。逻辑见 y4_upload.py。
# ---------------------------------------------------------------------------
def _y4_student(code):
    st, err = _scoped_student(code)
    if err:
        return None, (jsonify({"ok": False, "error": err[0]}), err[1])
    return st, None


def _y4_actor():
    import app_utils
    user = app_utils.current_user()
    return ((user.get("display_name") or user.get("advisor_name") or "").strip()
            or "admin")


@bp.route("/students/<code>/api/y4/status")
@admin_required
def api_y4_status(code):
    import y4_upload
    st, resp = _y4_student(code)
    if resp:
        return resp
    return jsonify({"ok": True, **y4_upload.status_payload(st)})


@bp.route("/students/<code>/api/y4/read", methods=["POST"])
@admin_required
def api_y4_read(code):
    """body: {slot, upload_id, file_name?}。文件先走 /api/upload/chunk（key=<SLOT>）。"""
    import y4_upload
    from blueprints import reports as _rep
    st, resp = _y4_student(code)
    if resp:
        return resp
    body = request.get_json(silent=True) or request.form or {}
    slot = str(body.get("slot") or "").strip().upper()
    upload_id = str(body.get("upload_id") or "").strip()
    file_name = str(body.get("file_name") or "").strip()
    if slot not in y4_upload.SLOTS:
        return jsonify({"ok": False, "error": "slot 必须是 A2/B3/B4/B6"}), 400
    if not upload_id or not _rep._UPLOAD_ID_RE.fullmatch(upload_id):
        return jsonify({"ok": False, "error": "upload_id 非法"}), 400
    src_dir = _rep.UPLOAD_DIR / upload_id
    if not src_dir.is_dir():
        return jsonify({"ok": False, "error": "未找到上传数据，请重新上传"}), 400
    parts, error = _rep._collect_chunk_plan(src_dir, slot)
    if error:
        return jsonify({"ok": False, "error": error}), 400
    if not parts:
        return jsonify({"ok": False, "error": "没有收到这份资料的上传数据"}), 400
    try:
        job_id, position = y4_upload.start_read(
            st, slot, parts, file_name, _y4_actor())
    except y4_upload.Conflict as exc:
        return jsonify({"ok": False, "error": str(exc)}), 409
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    import shutil
    shutil.rmtree(str(src_dir), ignore_errors=True)
    return jsonify({"ok": True, "job_id": job_id, "position": position})


@bp.route("/students/<code>/api/y4/jobs/<int:job_id>/retry", methods=["POST"])
@admin_required
def api_y4_retry(code, job_id):
    import y4_upload
    st, resp = _y4_student(code)
    if resp:
        return resp
    try:
        new_id, position = y4_upload.retry_read(job_id, st, _y4_actor())
    except LookupError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404
    except y4_upload.Conflict as exc:
        return jsonify({"ok": False, "error": str(exc)}), 409
    except FileNotFoundError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"ok": True, "job_id": new_id, "position": position})


@bp.route("/students/<code>/api/y4/build", methods=["POST"])
@admin_required
def api_y4_build(code):
    import y4_upload
    st, resp = _y4_student(code)
    if resp:
        return resp
    try:
        job_id, position = y4_upload.start_build(st, _y4_actor())
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"ok": True, "job_id": job_id, "position": position})


@bp.route("/students/<code>/api/y4/build/file")
@admin_required
def api_y4_build_file(code):
    """下载已生成的 Y4 PDF。默认新版（v2）；?legacy=1 取旧版。"""
    import y4_upload
    from flask import send_file
    from urllib.parse import quote
    st, resp = _y4_student(code)
    if resp:
        return resp
    rd = y4_upload.current_round(st["id"])
    build = rd["state"]["build"]
    key = "v1_path" if request.args.get("legacy") == "1" else "v2_path"
    path = build.get(key) or ""
    if not path or not y4_upload._abs(path).exists():
        return jsonify({"ok": False, "error": "报告还没有生成"}), 404
    record = (_db.get_report_raw(rd["report_id"]) if rd["report_id"] else None) or {}
    raw = record.get("raw") or {}
    if y4_upload.build_name_is_stale(build, raw, st.get("name") or ""):
        return jsonify({"ok": False, "error": "学生姓名已更新，请重新生成报告后下载"}), 409
    if y4_upload.build_school_is_stale(build, raw, record.get("student_school")):
        return jsonify({"ok": False, "error": "学生学校已更新，请重新生成报告后下载"}), 409
    name = f"凭远Y4评测报告_{(st.get('name') or '').replace('/', '_').replace(' ', '')}.pdf"
    r = send_file(str(y4_upload._abs(path)), mimetype="application/pdf",
                  as_attachment=True, download_name=name)
    r.headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(name)}"
    return r


@bp.route("/students/<code>/api/y4/new-round", methods=["POST"])
@admin_required
def api_y4_new_round(code):
    import y4_upload
    st, resp = _y4_student(code)
    if resp:
        return resp
    round_id = y4_upload.new_round(st, _y4_actor())
    return jsonify({"ok": True, "round_id": round_id, "report_id": None})


@bp.route("/students/<code>/api/y4/slots/<slot>/file")
@admin_required
def api_y4_slot_file(code, slot):
    import y4_upload
    from flask import send_file
    st, resp = _y4_student(code)
    if resp:
        return resp
    slot = slot.upper()
    if slot not in y4_upload.SLOTS:
        return jsonify({"ok": False, "error": "slot 必须是 A2/B3/B4/B6"}), 400
    rd = y4_upload.current_round(st["id"])
    path = y4_upload.original_path(rd["id"], slot) if rd["id"] else None
    if path is None or not path.exists():
        return jsonify({"ok": False, "error": "没有这份原文件"}), 404
    name = rd["state"]["slots"][slot].get("file_name") or f"{slot}.pdf"
    return send_file(str(path), mimetype="application/pdf",
                     as_attachment=False, download_name=name)
