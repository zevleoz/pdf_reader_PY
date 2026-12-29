"""工具蓝图：预约管理、解读会纪要、内部下载、Prompt Lab。"""
from __future__ import annotations

import json
import re
import os
import secrets
from uuid import UUID
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from typing import Any, Dict, List

from flask import (Blueprint, abort, current_app, jsonify, make_response, redirect,
                   render_template, request, send_file, url_for)
from sqlalchemy.exc import IntegrityError

import booking_signup
import db as _db
from blueprints.auth import _csrf_required, start_staff_session
import extract
import evaluation_rules as _eval_rules
import feishu_notify
from minutes_schema import validate_minutes, minutes_to_markdown
from minutes_docx import build_minutes_docx
from app_utils import (BASE_DIR, DATA_DIR, admin_required, role_required,
                       student_scoped, minutes_scoped, _student_forbidden,
                       _report_forbidden, _minutes_forbidden, can_see_full,
                       _advisor_scope, current_user, get_csrf_token, is_authenticated, rate_check)
from ai_client import (_assemble_e4_protocol, _build_phase1_md_text,
                       _build_qualification_view, _build_y4_interpret_context,
                       _build_y4_payload, _dashscope_chat,
                       _determine_list_placement, _e4_step2_system,
                       _e4_step2_tail, _e4_step3_system,
                       _finalize_y4_interpretation, _format_e4_line,
                       _get_student_name_from_items, _sanitize_e4_step2,
                       urlopen_with_retry)

bp = Blueprint("tools", __name__)


@bp.route("/transcript")
@bp.route("/tools/transcript")
@role_required('admin', 'advisor')
def transcript_page():
    """Render the transcript upload / summary generation page."""
    return render_template("transcript.html", nav_active="tools.transcript")


@bp.route("/api/transcript", methods=["POST"])
@admin_required
def api_transcript():
    import urllib.request as _ureq

    data = request.get_json(force=True)
    transcript_text = (data.get("transcript") or "").strip()
    student_name = (data.get("student_name") or "").strip()
    student_grade = (data.get("student_grade") or "").strip()
    student_gender = (data.get("student_gender") or "").strip()
    student_id = data.get("student_id")
    report_id = data.get("report_id")
    custom_prompt = (data.get("custom_prompt") or "").strip()

    if len(transcript_text) < 50:
        return jsonify({"ok": False, "error": "逐字稿太短，至少 50 字"}), 400

    # ------------------------------------------------------------------
    # 1) Resolve student + report info (if student_id/report_id given)
    # ------------------------------------------------------------------
    resolved_sid = None
    resolved_rid = None
    if student_id:
        try:
            resolved_sid = int(student_id)
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "student_id 格式错误"}), 400
    if report_id:
        try:
            resolved_rid = int(report_id)
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "report_id 格式错误"}), 400

    # Advisor 数据隔离：advisor 只能为名下学生/报告写入纪要（admin 不隔离）
    denied = _student_forbidden(resolved_sid) if resolved_sid else None
    if not denied and resolved_rid:
        denied = _report_forbidden(resolved_rid)
    if denied:
        return denied

    report_summary = "（暂无测评数据）"

    if resolved_rid:
        # Specific report given → use its raw data
        rec = _db.get_report_raw(resolved_rid)
        if rec:
            raw = rec.get("raw") or {}
            schema_items = raw.get("schema_124", [])
            lines = []
            for item in schema_items:
                val = item.get("value", "")
                if val and str(val).strip() not in ("", "—", None):
                    lines.append(f"  {item.get('label', item.get('code', '?'))}: {val}")
            if lines:
                report_summary = "\n".join(lines[:60])
            # Fill empty student info from report record
            if not student_name:
                student_name = rec.get("student_name", "")
            stu_info = (raw.get("student") or {}) if isinstance(raw, dict) else {}
            if not student_grade:
                student_grade = rec.get("grade") or stu_info.get("grade", "") or ""
            if not student_gender:
                student_gender = stu_info.get("gender", "") or ""
    elif resolved_sid:
        # Student only, no specific report → take the latest report for that student
        reports = _db.get_student_reports(resolved_sid)
        if reports:
            latest = reports[0]
            resolved_rid = latest.get("id")
            rec = _db.get_report_raw(resolved_rid)
            if rec:
                raw = rec.get("raw") or {}
                schema_items = raw.get("schema_124", [])
                lines = []
                for item in schema_items:
                    val = item.get("value", "")
                    if val and str(val).strip() not in ("", "—", None):
                        lines.append(f"  {item.get('label', item.get('code', '?'))}: {val}")
                if lines:
                    report_summary = "\n".join(lines[:60])
                if not student_name:
                    student_name = rec.get("student_name", "")
                stu_info = (raw.get("student") or {}) if isinstance(raw, dict) else {}
                if not student_grade:
                    student_grade = rec.get("grade") or stu_info.get("grade", "") or ""
                if not student_gender:
                    student_gender = stu_info.get("gender", "") or ""
        # If student has no reports, fallback to name from students table
        if not student_name:
            for s in _db.get_students():
                if s["id"] == resolved_sid:
                    student_name = s.get("name", "")
                    student_grade = student_grade or s.get("grade", "") or ""
                    break
    else:
        # Backward-compat: read current-session report_data.json
        report_path = DATA_DIR / "report_data.json"
        if report_path.exists():
            try:
                rd = json.loads(report_path.read_text(encoding="utf-8"))
                s124 = rd.get("schema_124", [])
                lines = []
                for item in s124:
                    val = item.get("value", "")
                    if val and str(val).strip() not in ("", "—", None):
                        lines.append(f"  {item.get('label', item.get('code', '?'))}: {val}")
                if lines:
                    report_summary = "\n".join(lines[:60])
                # Also autofill student info
                stu_info = rd.get("student", {}) or {}
                if not student_name:
                    student_name = stu_info.get("name", "")
                if not student_grade:
                    student_grade = stu_info.get("grade", "") or ""
                if not student_gender:
                    student_gender = stu_info.get("gender", "") or ""
            except Exception:
                pass

    # ------------------------------------------------------------------
    # 2) Build system prompt (custom_prompt overrides file)
    # ------------------------------------------------------------------
    # structured_mode: 无 custom_prompt 且 v2 结构化 Prompt 存在时，走 JSON 输出管线。
    structured_mode = False
    if custom_prompt:
        system_prompt = custom_prompt
    else:
        v2_path = BASE_DIR / "prompts" / "transcript_summary_v2.md"
        if v2_path.exists():
            system_prompt = v2_path.read_text(encoding="utf-8")
            structured_mode = True
        else:
            prompt_path = BASE_DIR / "prompts" / "transcript_summary.md"
            system_prompt = prompt_path.read_text(encoding="utf-8") if prompt_path.exists() else "你是解读会纪要撰写人。"

    # No string-replace on system_prompt. All dynamic context goes in user
    # message to match the user prompt's framing ("基于接下来提供的...").

    # ------------------------------------------------------------------
    # 3) Assemble messages
    # ------------------------------------------------------------------
    effective_name = student_name or "未填写"
    user_content = (
        "## 学生基本信息\n"
        f"姓名：{effective_name}\n"
        f"年级：{student_grade or '—'}\n"
        f"性别：{student_gender or '—'}\n\n"
        "## Y4 测评数据摘要（供交叉验证参考，如果和会议内容无关可以忽略）\n"
        f"{report_summary}\n\n"
        "## 解读会录音转写/会议纪要\n"
        f"{transcript_text[:12000]}\n\n"
        "请基于以上提供的录音转写/会议纪要，直接生成最终会议记录。"
    )

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_content},
    ]

    # ------------------------------------------------------------------
    # 4) Call DashScope API — prefer ITERATION_MODEL (qwen-flash by default)
    # ------------------------------------------------------------------
    dashscope_key = os.environ.get("DASHSCOPE_API_KEY", extract.DEFAULT_DASHSCOPE_KEY).strip()
    model_name = (
        os.environ.get("ITERATION_MODEL")
        or os.environ.get("AI_TEXT_MODEL")
        or "qwen-flash"
    )
    url = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
    req_body = {
        "model": model_name,
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": 8192,
    }
    if structured_mode:
        req_body["response_format"] = {"type": "json_object"}
    payload = json.dumps(req_body).encode("utf-8")
    req = _ureq.Request(
        url, data=payload,
        headers={"Authorization": f"Bearer {dashscope_key}",
                 "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen_with_retry(req, timeout=180) as resp:
            result = json.loads(resp.read().decode("utf-8"))
        raw_content = result["choices"][0]["message"]["content"]
    except Exception as exc:
        return jsonify({"ok": False, "error": f"AI 调用失败（已自动重试，仍失败）: {exc}"}), 500

    # ------------------------------------------------------------------
    # 5) Structured JSON → normalize → Markdown preview; 失败回退 legacy
    # ------------------------------------------------------------------
    minutes_json_str = None
    if structured_mode:
        try:
            parsed = json.loads(raw_content)
            d = validate_minutes(parsed)
            # 请求/报告解析出的学生信息优先于 LLM 抽取结果
            smeta = d["meeting_meta"]
            if student_name:
                smeta["student_name"] = student_name
            if student_grade:
                smeta["grade"] = student_grade
            if student_gender:
                smeta["gender"] = student_gender
            summary = minutes_to_markdown(d)
            minutes_json_str = json.dumps(d, ensure_ascii=False)
        except Exception as exc:
            print(f"[transcript] 结构化解析失败，回退 legacy: {exc}")
            summary = raw_content
    else:
        summary = raw_content

    # ------------------------------------------------------------------
    # 6) Fix title placeholder: 【学生姓名】 → actual name (legacy 路径)
    # ------------------------------------------------------------------
    if effective_name and effective_name != "未填写":
        summary = summary.replace("【学生姓名】", effective_name)

    # ------------------------------------------------------------------
    # 7) Persist to DB if student_id is linked
    # ------------------------------------------------------------------
    minutes_id = None
    if resolved_sid:
        try:
            minutes_id = _db.add_minutes(
                student_id=resolved_sid,
                report_id=resolved_rid,
                transcript_text=transcript_text[:50000],
                minutes_text=summary,
                minutes_json=minutes_json_str,
            )
        except Exception as e:
            print(f"[DB] 会议纪要保存失败 (非致命): {e}")

    return jsonify({
        "ok": True,
        "summary": summary,
        "minutes_id": minutes_id,
        "student_id": resolved_sid,
        "report_id": resolved_rid,
        "student_name": student_name,
        "student_grade": student_grade,
        "student_gender": student_gender,
    })


def _build_docx(summary_text: str, student_name: str = "", student_grade: str = "",
               student_gender: str = "") -> bytes:
    """Convert markdown-style meeting minutes text into a styled Word .docx file.
    Supports #/##/### ATX headings, **bold**, bullet lines (- / •), [ ]/[x] checkboxes,
    and quote lines. Preserves the old **一、xxx** bold-heading format for backward compat.
    Returns the raw bytes of the docx file.
    """
    import re
    import io
    from docx import Document
    from docx.shared import Pt, RGBColor, Cm
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    doc = Document()

    # ---- Page margins ----
    for section in doc.sections:
        section.top_margin = Cm(2.2)
        section.bottom_margin = Cm(2.2)
        section.left_margin = Cm(2.5)
        section.right_margin = Cm(2.5)

    # ---- Base styles ----
    style = doc.styles["Normal"]
    style.font.name = "微软雅黑"
    style.font.size = Pt(11)
    style.font.color.rgb = RGBColor(0x14, 0x14, 0x14)

    # ---- Title ----
    title_line = "凭远教育 · Y4 解读会会议纪要"
    if student_name:
        title_line += f" — {student_name}"
    title_p = doc.add_paragraph()
    title_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_run = title_p.add_run(title_line)
    title_run.bold = True
    title_run.font.size = Pt(18)
    title_run.font.color.rgb = RGBColor(0x14, 0x14, 0x14)
    title_run.font.name = "微软雅黑"
    title_p.paragraph_format.space_after = Pt(6)

    # ---- Student info table ----
    from datetime import datetime
    info_line = f"学生：{student_name or '—'}"
    if student_grade:
        info_line += f"　｜　年级：{student_grade}"
    if student_gender:
        info_line += f"　｜　性别：{student_gender}"
    info_line += f"　｜　生成时间：{datetime.now().strftime('%Y-%m-%d')}"
    meta_p = doc.add_paragraph()
    meta_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    meta_run = meta_p.add_run(info_line)
    meta_run.font.size = Pt(10)
    meta_run.font.color.rgb = RGBColor(0x6B, 0x72, 0x80)
    meta_p.paragraph_format.space_after = Pt(16)

    # ---- Red divider ----
    div_p = doc.add_paragraph()
    div_run = div_p.add_run("━" * 30)
    div_run.font.color.rgb = RGBColor(0xB3, 0x3A, 0x3A)
    div_run.font.size = Pt(10)
    div_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    div_p.paragraph_format.space_after = Pt(12)

    # ---- Parse lines and build document structure ----
    # Heading patterns: **一、** legacy bold-heading; ATX # / ## / ###
    heading_legacy_re = re.compile(r"^\s*\*\*(.+?)\*\*\s*(?:（(.+?)）)?\s*$")
    atx_h1_re = re.compile(r"^\s*#\s+(.+?)\s*$")
    atx_h2_re = re.compile(r"^\s*##\s+(.+?)\s*$")
    atx_h3_re = re.compile(r"^\s*###\s+(.+?)\s*$")
    # Bullet markers
    bullet_chars = ("•", "·", "-", "*", "【")

    lines = summary_text.split("\n")

    for raw in lines:
        line = raw.rstrip()
        stripped = line.strip()

        # Skip separator lines like "---"
        if re.match(r"^-+$", stripped) or re.match(r"^=+$", stripped) or re.match(r"^━+$", stripped):
            continue
        if stripped.startswith("> ") or stripped == ">":
            # Markdown quote line → treat as italic small paragraph
            if stripped == ">":
                continue
            q = stripped[2:].strip()
            if q:
                p = doc.add_paragraph()
                run = p.add_run(q)
                run.italic = True
                run.font.size = Pt(10)
                run.font.color.rgb = RGBColor(0x4A, 0x4A, 0x4A)
            continue

        # === ATX headings (new prompt format, check first so # wins over other patterns) ===
        m_h1 = atx_h1_re.match(stripped)
        if m_h1:
            hp = doc.add_paragraph()
            r = hp.add_run(m_h1.group(1).strip())
            r.bold = True
            r.font.size = Pt(16)
            r.font.color.rgb = RGBColor(0xB3, 0x3A, 0x3A)  # red (H1)
            r.font.name = "微软雅黑"
            hp.paragraph_format.space_before = Pt(14)
            hp.paragraph_format.space_after = Pt(6)
            continue
        m_h2 = atx_h2_re.match(stripped)
        if m_h2:
            hp = doc.add_paragraph()
            r = hp.add_run(m_h2.group(1).strip())
            r.bold = True
            r.font.size = Pt(14)
            r.font.color.rgb = RGBColor(0xB3, 0x3A, 0x3A)  # deep red (H2)
            r.font.name = "微软雅黑"
            hp.paragraph_format.space_before = Pt(12)
            hp.paragraph_format.space_after = Pt(4)
            continue
        m_h3 = atx_h3_re.match(stripped)
        if m_h3:
            hp = doc.add_paragraph()
            r = hp.add_run(m_h3.group(1).strip())
            r.bold = True
            r.font.size = Pt(12)
            r.font.color.rgb = RGBColor(0x14, 0x14, 0x14)  # ink (H3)
            r.font.name = "微软雅黑"
            hp.paragraph_format.space_before = Pt(10)
            hp.paragraph_format.space_after = Pt(3)
            continue

        # Legacy heading: **一、核心发现 · 3 条**（...）
        m_leg = heading_legacy_re.match(stripped)
        if m_leg:
            section_title = m_leg.group(1).strip()
            section_subtitle = m_leg.group(2).strip() if m_leg.group(2) else None
            hp = doc.add_paragraph()
            hrun = hp.add_run(section_title)
            hrun.bold = True
            hrun.font.size = Pt(14)
            hrun.font.color.rgb = RGBColor(0xB3, 0x3A, 0x3A)
            hrun.font.name = "微软雅黑"
            hp.paragraph_format.space_before = Pt(12)
            hp.paragraph_format.space_after = Pt(4)
            if section_subtitle:
                subrun = hp.add_run(f" （{section_subtitle}）")
                subrun.bold = False
                subrun.font.size = Pt(10)
                subrun.font.color.rgb = RGBColor(0x8A, 0x8A, 0x8A)
            continue

        if not stripped:
            continue  # empty line

        # Check if it's a sub-heading line (bold **...** without a bullet)
        if stripped.startswith("**") and stripped.endswith("**") and not any(stripped.startswith(b) for b in bullet_chars):
            subh = stripped[2:-2]
            hp2 = doc.add_paragraph()
            r2 = hp2.add_run(subh)
            r2.bold = True
            r2.font.size = Pt(11.5)
            r2.font.color.rgb = RGBColor(0x14, 0x14, 0x14)
            hp2.paragraph_format.space_before = Pt(8)
            hp2.paragraph_format.space_after = Pt(2)
            continue

        # Bullet lines (starts with bullet char, possibly after whitespace)
        is_bullet = False
        content = stripped
        checkbox = ""
        # Strip leading bullet marker
        lead = re.match(r"^(\s*[-•·*·]\s*(?:\[\s*[xX\s]\]\s*)?)", content)
        if lead:
            marker = lead.group(1)
            if "[ ]" in marker or "［］" in marker or "[  ]" in marker:
                checkbox = "☐"
            elif re.search(r"\[\s*[xX]\s*\]", marker):
                checkbox = "☑"
            content = content[lead.end():].strip()
            is_bullet = True

        if not is_bullet and (content.startswith("【") or content.startswith("• ") or content.startswith("· ")):
            is_bullet = True
            if content.startswith("• "):
                content = content[2:]
            elif content.startswith("· "):
                content = content[2:]

        # Strip inline **...** bold markers and convert to rich runs
        tokens = re.split(r"(\*\*[^*]+\*\*)", content)
        if is_bullet:
            bullet_prefix = f"{checkbox} • " if checkbox else "• "
            # Build paragraph with bullet marker (no List Bullet style for consistency)
            p2 = doc.add_paragraph()
            b_run = p2.add_run(bullet_prefix)
            b_run.font.color.rgb = RGBColor(0xB3, 0x3A, 0x3A)
            b_run.bold = True
            p2.paragraph_format.space_before = Pt(2)
            p2.paragraph_format.space_after = Pt(2)
            p2.paragraph_format.left_indent = Cm(0.6)
            # Append content tokens
            for tok in tokens:
                if tok.startswith("**") and tok.endswith("**"):
                    r = p2.add_run(tok[2:-2])
                    r.bold = True
                    r.font.size = Pt(11)
                else:
                    r = p2.add_run(tok)
                    r.font.size = Pt(11)
            continue

        # Plain paragraph (non-heading, non-bullet)
        pp = doc.add_paragraph()
        pp.paragraph_format.space_before = Pt(2)
        pp.paragraph_format.space_after = Pt(2)
        pp.paragraph_format.line_spacing = Pt(20)
        for tok in tokens:
            if tok.startswith("**") and tok.endswith("**"):
                r = pp.add_run(tok[2:-2])
                r.bold = True
                r.font.size = Pt(11)
            else:
                r = pp.add_run(tok)
                r.font.size = Pt(11)

    # ---- Footer divider ----
    doc.add_paragraph()
    footer_div = doc.add_paragraph()
    fd_run = footer_div.add_run("— 凭远教育 · Y4 综合测评系统 —")
    fd_run.font.size = Pt(9)
    fd_run.font.color.rgb = RGBColor(0x8A, 0x8A, 0x8A)
    footer_div.alignment = WD_ALIGN_PARAGRAPH.CENTER

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@bp.route("/api/transcript/docx", methods=["POST"])
@admin_required
def api_transcript_docx():
    """Generate minutes as DOCX file.

    Two input modes:
      A) {minutes_id: N} → load from DB, auto-fills student info + minutes_text
      B) {summary, student_name, student_grade, student_gender} → legacy mode

    Returns the .docx binary as attachment download.
    """
    data = request.get_json(force=True)
    minutes_id = data.get("minutes_id")
    summary_text = ""
    student_name = ""
    student_grade = ""
    student_gender = ""
    minutes_json = None

    if minutes_id:
        if not can_see_full():
            return jsonify({"ok": False, "error": "当前账号不显示纪要内容。"}), 403
        # Advisor 数据隔离：advisor 只能下载名下学生的纪要
        denied = _minutes_forbidden(int(minutes_id))
        if denied:
            return denied
        mrec = _db.get_minutes(int(minutes_id))
        if not mrec:
            return jsonify({"ok": False, "error": "纪要不存在"}), 404
        summary_text = mrec.get("minutes_text", "") or ""
        student_name = mrec.get("student_name", "") or ""
        student_grade = mrec.get("student_grade", "") or ""
        student_gender = mrec.get("student_gender", "") or ""
        minutes_json = mrec.get("minutes_json")
    else:
        summary_text = (data.get("summary") or "").strip()
        student_name = (data.get("student_name") or "").strip()
        student_grade = (data.get("student_grade") or "").strip()
        student_gender = (data.get("student_gender") or "").strip()

    # 结构化纪要优先走模板渲染；无 minutes_json 则回退旧渲染器（含手动编辑后的记录）
    if minutes_json:
        try:
            d = validate_minutes(json.loads(minutes_json))
            smeta = d["meeting_meta"]
            if student_name:
                smeta["student_name"] = student_name
            if student_grade:
                smeta["grade"] = student_grade
            if student_gender:
                smeta["gender"] = student_gender
            docx_bytes = build_minutes_docx(d)
        except Exception as exc:
            print(f"[transcript/docx] 结构化渲染失败，回退 legacy: {exc}")
            docx_bytes = None
    else:
        docx_bytes = None

    if docx_bytes is None:
        if not summary_text:
            return jsonify({"ok": False, "error": "纪要内容为空"}), 400
        try:
            docx_bytes = _build_docx(summary_text, student_name, student_grade, student_gender)
        except Exception as exc:
            import traceback
            tb = traceback.format_exc()
            return jsonify({"ok": False, "error": f"DOCX 生成失败: {exc}", "trace": tb}), 500

    filename_suffix = student_name if student_name else "纪要"
    filename = f"凭远Y4解读会纪要_{filename_suffix}.docx"
    safe_name = filename.encode("utf-8").decode("latin-1", "ignore")
    from urllib.parse import quote
    from flask import Response
    resp = Response(
        docx_bytes,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            # filename* 必须为纯 ASCII（RFC 5987 percent-encoding），否则 WSGI latin-1 编码报错
            "Content-Disposition": f"attachment; filename=\"{safe_name}\"; filename*=UTF-8''{quote(filename)}"
        }
    )
    return resp


# ---------------------------------------------------------------------------
# Meeting minutes management APIs
# ---------------------------------------------------------------------------

@bp.route("/api/students/<int:student_id>/minutes")
@admin_required
@student_scoped
def api_student_minutes(student_id):
    """List all historical meeting minutes for a student (desc by created_at)."""
    if not can_see_full():
        return jsonify({"ok": True, "minutes": [], "restricted": True})
    items = _db.get_minutes_by_student(student_id)
    return jsonify({"ok": True, "minutes": items})


@bp.route("/api/minutes/<int:minutes_id>")
@admin_required
@minutes_scoped
def api_minutes_detail(minutes_id):
    """Get single meeting minutes: transcript + minutes_text + student info."""
    if not can_see_full():
        return jsonify({"ok": False, "error": "当前账号不显示纪要内容。"}), 403
    item = _db.get_minutes(minutes_id)
    if not item:
        return jsonify({"ok": False, "error": "纪要不存在"}), 404
    return jsonify({"ok": True, **item})


@bp.route("/api/minutes/<int:minutes_id>", methods=["PUT"])
@admin_required
@minutes_scoped
def api_minutes_update(minutes_id):
    """Update minutes (e.g. re-generate with new transcript / manual edits)."""
    data = request.get_json(force=True) or {}
    fields = {}
    for k in ("transcript_text", "minutes_text", "report_id"):
        if k in data and data[k] is not None:
            fields[k] = data[k]
    # 手动编辑 minutes_text 会使其结构化版本过期 → 置空 minutes_json，DOCX 回退 legacy 渲染
    if "minutes_text" in fields:
        fields["minutes_json"] = None
    if not fields:
        return jsonify({"ok": True})
    try:
        _db.update_minutes(minutes_id, **fields)
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    return jsonify({"ok": True})


@bp.route("/api/minutes/<int:minutes_id>", methods=["DELETE"])
@admin_required
@minutes_scoped
def api_minutes_delete(minutes_id):
    try:
        _db.delete_minutes(minutes_id)
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    return jsonify({"ok": True})


@bp.get("/christmas/y4")
@bp.get("/2027/y4")
def christmas_letter():
    return render_template("christmas/letter.html")


@bp.get("/booking/early-decision")
def early_decision_page():
    return render_template("christmas/booking.html")


@bp.get("/christmas/assets/<any('style.css','booking.css','scene.js','booking.js'):filename>")
def christmas_asset(filename):
    return send_file(BASE_DIR / "static" / "christmas" / filename)


@bp.route("/booking")
def booking_page():
    family = "invite" in request.args or request.args.get("family") == "1"
    management_requested = any(key in request.args for key in ("mine", "edit"))
    user = current_user() if not family and is_authenticated() else {}
    staff = user.get("role") in ("admin", "advisor", "front", "booking")
    if management_requested and not staff:
        if user:
            abort(403)
        return redirect(url_for("auth.login_page", next=request.full_path))

    mine = staff and request.args.get("mine") == "1"
    edit = None
    linked = None
    back = None
    initial_advisor = (user.get("advisor_name") or user.get("display_name") or "") if staff else ""
    offices = _owned_offices(user) if staff else None
    now = _booking_now() if staff else None
    if staff and request.args.get("edit") is not None:
        booking_id = request.args.get("edit", type=int)
        if booking_id is None:
            abort(404)
        rows = _db.staff_bookings(user["user_id"], booking_id=booking_id)
        if not rows:
            abort(404)
        edit = rows[0]
        if not _may_manage_own_booking(edit, now, offices):
            abort(403)
        back = "/booking?mine=1"
    elif staff:
        code = request.args.get("student", "").strip()
        if code and user["role"] in ("admin", "advisor"):
            student = _db.get_student_by_code(code)
            scope = None if user["role"] == "admin" else _advisor_scope()
            if student and (scope is None or student.get("advisor_name") == scope):
                linked = {"code": code, "name": student["name"],
                          "single_parent": _booking_single_parent(student.get("single_parent")) == "true"}
                if request.args.get("from") == "student":
                    back = url_for("app_shell.app_page", rest="students/" + code)
        if user["role"] == "front":
            back = "/app/handoff"
        elif user["role"] in ("admin", "advisor") and request.args.get("from") == "calendar":
            back = "/app/booking"

    bookings = _db.staff_bookings(user["user_id"]) if mine else []
    for record in bookings:
        record["can_manage"] = _may_manage_own_booking(record, now, offices)
        record["ends_at"] = record["appointment_time"] + _db.SESSION_DURATION
    template = "my_bookings.html" if mine else "booking.html"
    response = make_response(render_template(template, staff=staff, edit=edit, linked=linked,
                                              back=back, bookings=bookings,
                                              initial_advisor=initial_advisor,
                                              booking_only=staff and user["role"] == "booking",
                                              booking_returning=not family and not staff,
                                              booking_csrf=get_csrf_token() if staff else ""))
    response.headers["Cache-Control"] = "private, no-store"
    return response


# ---------------------------------------------------------------------------
# Booking helpers (offices, slot rules)
# ---------------------------------------------------------------------------
SLOT_CAPACITY = _db.SLOT_CAPACITY
BOOKING_MAX_DAYS_AHEAD = _db.BOOKING_MAX_DAYS_AHEAD


def _err(msg: str, code: int = 400):
    return jsonify({"ok": False, "error": msg}), code


def _resolve_location(raw, *, active_only: bool):
    """Return (location_id, error_response). raw 为空 → 上海。"""
    if raw in (None, ""):
        return _db.get_default_location_id(), None
    try:
        loc_id = int(raw)
    except (TypeError, ValueError):
        return None, _err("办公室参数错误")
    loc = _db.get_location(loc_id)
    if not loc or (active_only and not loc["active"]):
        return None, _err("办公室不存在", 404)
    return loc_id, None


def _staff_booking_location(raw, *, active_only):
    if raw in (None, ""):
        offices = _db.list_user_office_ids(current_user()["user_id"])
        if len(offices) > 1:
            return None, _err("请选择办公室")
        if offices:
            raw = offices[0]
    return _resolve_location(raw, active_only=active_only)


def _staff_offices(user):
    offices = _db.list_locations()
    if user["role"] == "front":
        allowed = set(_db.list_user_office_ids(user["user_id"]))
        offices = [office for office in offices if office["id"] in allowed]
    return offices


def _staff_create_location(user, raw):
    offices = _staff_offices(user)
    if user["role"] == "front" and not offices:
        return None, _err("当前账号未配置可预约的办公室，请联系管理员", 403)
    if user["role"] == "front" and raw in (None, ""):
        if len(offices) > 1:
            return None, _err("请选择办公室")
        raw = offices[0]["id"]
    location_id, bad = _staff_booking_location(raw, active_only=True)
    if not bad and location_id not in {office["id"] for office in offices}:
        return None, _err("无权为该办公室预约", 403)
    return location_id, bad


@bp.route("/api/bookings/staff/options")
@role_required("admin", "advisor", "front", "booking")
def api_staff_booking_options():
    user = current_user()
    day_text = request.args.get("date")
    today = _booking_now().date()
    if day_text is None:
        offices = _staff_offices(user)
        return jsonify(ok=True, locations=[{"id": o["id"], "name": o["name"]} for o in offices],
                       today=today.isoformat(),
                       last=(today + timedelta(days=BOOKING_MAX_DAYS_AHEAD)).isoformat())
    try:
        day = date.fromisoformat(day_text)
    except ValueError:
        return _err("日期格式错误")
    loc_id, bad = _staff_create_location(user, request.args.get("loc"))
    bad = bad or _date_window_error(day)
    if bad:
        return bad
    return _available_date(day, loc_id)


def _booking_now():
    return datetime.now(ZoneInfo("Asia/Shanghai")).replace(tzinfo=None)


def _date_window_error(d: date):
    today = _booking_now().date()
    if not today < d <= today + timedelta(days=BOOKING_MAX_DAYS_AHEAD):
        return _err("需提前一天预约，且只能预约未来 30 天内的时间")


def _owned_offices(user):
    return _db.list_user_office_ids(user["user_id"]) if user["role"] == "front" else None


def _may_manage_own_booking(booking, now, offices):
    return (booking["status"] in ("pending", "confirmed")
            and booking["appointment_time"] > now
            and (offices is None or booking["location_id"] in offices))


def _slot_error(location_id: int, appt, *, public=False):
    """时段必须是标准时段、该办公室未关闭且未满。通过返回 None。"""
    time_slot_str = appt.strftime("%H:%M")
    if time_slot_str not in _db.TIME_SLOTS or appt.second or appt.microsecond:
        return _err("时间不在可预约时段内")
    booking_date = appt.date()
    capacity = _db.effective_slot_capacity(location_id, appt, SLOT_CAPACITY)
    if capacity <= 0:
        return _err("该时段已关闭，请选择其他时间", 409)
    booked = _db.get_slot_booking_counts(booking_date, location_id).get(time_slot_str, 0)
    if booked >= capacity:
        if public:
            return _err("该时段已满，请选择其他时间", 409)
        return _err(f"该时段已满（{booked}/{capacity}），请选择其他时间", 409)
    avail_map = {e["time_slot"]: e["is_available"]
                 for e in _db.get_availability(booking_date, location_id)}
    if not avail_map.get(time_slot_str, True):
        return _err("该时段已关闭，请选择其他时间", 409)
    return None


def _slot_race_error(e, *, public=False):
    if e.kind == "closed":
        return _err("该时段已关闭，请选择其他时间", 409)
    cap = getattr(e, "capacity", None)
    cap = SLOT_CAPACITY if cap is None else cap
    if cap <= 0:
        return _err("该时段已关闭，请选择其他时间", 409)
    if public:
        return _err("该时段已满，请选择其他时间", 409)
    return _err(f"该时段已满（{e.booked}/{cap}），请选择其他时间", 409)


def _parse_appt(data):
    try:
        raw = str(data.get("appointment_time", ""))
        appointment = datetime.fromisoformat(raw[:-1] + "+00:00" if raw.endswith("Z") else raw)
        if appointment.tzinfo is not None:
            appointment = appointment.astimezone(ZoneInfo("Asia/Shanghai")).replace(tzinfo=None)
        return appointment, None
    except (ValueError, OverflowError):
        return None, _err("时间格式错误")


@bp.route("/api/locations")
def api_locations():
    # 账号管理需要看到已停用但仍有授权的办公室，避免主办公室标记消失。
    wants_inactive = request.args.get("include_inactive") in ("1", "true")
    show_inactive = wants_inactive and current_user().get("role") in ("admin", "advisor")
    if request.args.get("bookable") == "1":
        today = _booking_now().date()
        end = today + timedelta(days=BOOKING_MAX_DAYS_AHEAD)
        rows = []
        for office in _db.list_locations():
            days = _open_days(office["id"], today + timedelta(days=1), end)
            rows.append(dict(id=office["id"], name=office["name"], can_book=any(days.values())))
        return jsonify(ok=True, locations=rows)
    rows = _db.list_locations(active_only=not show_inactive)
    return jsonify({"ok": True, "locations": [
        {"id": l["id"], "name": l["name"], **({"active": l["active"]} if show_inactive else {})}
        for l in rows]})


# ---------------------------------------------------------------------------
# Task C：预约来源 / 家长邀请 / 交接 / 测评师分配
# ---------------------------------------------------------------------------
BOOKING_SOURCE_LABELS = {
    "internal": "内部代约",
    "parent": "家长预约",
    "walk_in": "到店",
    "referral": "顾问预约",
    "other": "其他",
}


def _source_label(source: str) -> str:
    if source == "partner":
        return "合作平台预约"
    return BOOKING_SOURCE_LABELS.get(source or "", "家长预约")


def _clean_source(value, default: str = "parent") -> str:
    source = (value or "").strip()
    return source if source in BOOKING_SOURCE_LABELS else default


def _invite_serializer():
    from itsdangerous import URLSafeTimedSerializer
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"],
                                  salt="youth-booking-invite")


def _make_invite(location_id: int, source: str) -> str:
    user = current_user()
    return _invite_serializer().dumps({
        "nonce": secrets.token_urlsafe(12),
        "loc": int(location_id),
        "source": _clean_source(source, "parent"),
        "by": user.get("user_id"),
        "name": user.get("display_name") or "",
        "advisor_name": user.get("advisor_name") or "",
    })


def _read_invite(token: str):
    if not token:
        return None
    try:
        return _invite_serializer().loads(token, max_age=60 * 60 * 24 * 30)
    except Exception:
        return None


def _handoff_forbidden(booking: dict):
    """预约交接的访问控制：admin 全量；advisor 仅名下；front 仅当日本办公室。"""
    user = current_user()
    role = user.get("role")
    if role == "admin":
        return None
    if role == "advisor":
        scope = _advisor_scope()
        if scope is not None and (booking.get("advisor_name") or "") != scope:
            return _err("无权访问该预约", 403)
        return None
    if role == "front":
        if booking.get("status") == "cancelled":
            return _err("该预约已取消", 403)
        if booking.get("appointment_date") != _booking_now().date().isoformat():
            return _err("前台只能处理当天的预约", 403)
        allowed = _db.list_user_office_ids(user.get("user_id") or 0)
        if not allowed or booking.get("location_id") not in allowed:
            return _err("不属于当前办公室的预约", 403)
        return None
    return _err("无权访问该预约", 403)


def _booking_actions(booking, role):
    partner = booking.get("source") == "partner"
    return {
        "can_cancel": booking["status"] in ("pending", "confirmed")
                      and (role == "admin" or (role == "advisor" and not partner)),
        "can_delete": role == "admin" and booking["status"] == "cancelled"
                      and not partner and not booking["from_invite"],
    }


def _handoff_payload(booking: dict) -> dict:
    import questionnaire_store as _qs
    account = _qs.get_student_account(booking["student_id"]) if booking.get("student_id") else None
    source = booking.get("source") or ""
    return {
        **booking,
        **_booking_actions(booking, current_user()["role"]),
        "source_label": _source_label(source),
        "account": {
            "exists": bool(account),
            "username": (account or {}).get("username") or "",
            "is_active": (account or {}).get("is_active") or 0,
            "created_at": (account or {}).get("created_at"),
        },
        "portal_url": "/student/login",
    }


@bp.route("/api/bookings/invite", methods=["POST"])
@role_required('admin', 'advisor')
def api_booking_invite():
    """生成家长预约邀请链接（30 天有效，落单后不可复用）。"""
    data = request.get_json(force=True, silent=True) or {}
    loc_id, bad = _staff_booking_location(data.get("location_id"), active_only=True)
    if bad:
        return bad
    token = _make_invite(loc_id, data.get("source") or "parent")
    return jsonify({"ok": True, "invite_token": token,
                    "url": f"/booking?invite={token}&loc={loc_id}",
                    "source": _clean_source(data.get("source"), "parent"),
                    "source_label": _source_label(_clean_source(data.get("source"), "parent"))})


def _booking_single_parent(value):
    return "true" if value in (True, "true", "1", 1, "on") else "false"


def _booking_intake_fields(data, *, contact_required=False):
    understands_basic_chinese = data.get("understands_basic_chinese")
    if understands_basic_chinese is not None and not isinstance(understands_basic_chinese, bool):
        return None, _err("请选择学生是否能看懂基本中文")
    fields = ({"understands_basic_chinese": understands_basic_chinese}
              if understands_basic_chinese is not None else {})
    chinese_at_native_level = data.get("chinese_at_native_level")
    if chinese_at_native_level is not None:
        if not isinstance(chinese_at_native_level, bool):
            return None, _err("请选择中文是否为母语或者达到母语水平")
        fields["chinese_at_native_level"] = chinese_at_native_level
    keys = ("student_nickname", "parent_name", "parent_phone")
    if not contact_required and not any(key in data for key in keys):
        return fields, None
    nickname, parent_name, phone = (data.get(key, "") for key in keys)
    if not isinstance(nickname, str) or len(nickname.strip()) > 100:
        return None, _err("学生常用名最多 100 字")
    if not isinstance(parent_name, str) or not parent_name.strip() or len(parent_name.strip()) > 100:
        return None, _err("请填写家长姓名（最多 100 字）")
    phone = booking_signup.normalize_identifier(phone)
    if not phone.startswith("+") or "@" in phone:
        return None, _err("请输入有效的家长手机号")
    fields.update(student_nickname=nickname.strip(), parent_name=parent_name.strip(), parent_phone=phone)
    return fields, None


@bp.route("/api/booking", methods=["POST"])
def api_booking():
    return _create_booking_without_login(intake=False)


@bp.route("/api/booking/intake", methods=["POST"])
def api_booking_intake():
    return _create_booking_without_login(intake=True)


@bp.post("/api/booking/early-decision")
def api_early_decision_booking():
    return _create_booking_without_login(intake=False, early_decision=True)


def _create_booking_without_login(*, intake, early_decision=False):
    """Create a separate intake record without matching existing students by name."""
    data = request.get_json(force=True, silent=True)
    if not isinstance(data, dict):
        return _err("预约参数错误")
    name = data.get("student_name") or ""
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
        return _err("请填写学生全名（最多 100 字）")
    name = name.strip()
    intake_fields, bad = _booking_intake_fields(data, contact_required=intake)
    if bad:
        return bad
    advisor = data.get("advisor_name") or ""
    if not isinstance(advisor, str) or len(advisor.strip()) > 100:
        return _err("请填写顾问姓名（最多 100 字）")
    advisor = advisor.strip()
    if (intake or early_decision) and not advisor:
        return _err("请填写顾问姓名")
    if (intake or early_decision) and data.get("location_id") in (None, ""):
        return _err("请选择办公室")
    if early_decision:
        university = data.get("school")
        if not isinstance(university, str) or not 1 <= len(university.strip()) <= 100:
            return _err("请填写录取大学（最多 100 字）")
        if data.get("understands_basic_chinese") is not True:
            return _err("请确认可以看懂基础中文")
        if data.get("invite"):
            return _err("请使用早申专属预约入口")
    appt_time, bad = _parse_appt(data)
    if bad:
        return bad
    invite = data.get("invite") or ""
    if not isinstance(invite, str):
        return _err("邀请链接无效或已过期")
    invite = invite.strip()
    invite_data = _read_invite(invite) if invite else None
    if invite and not invite_data:
        return _err("邀请链接无效或已过期", 400)
    if invite_data:
        if _db.get_booking_by_invite(invite):
            return _err("该邀请链接已预约过，请联系顾问", 409)
        loc_id, bad = _resolve_location(invite_data.get("loc"), active_only=True)
        if bad:
            return bad
        requested_loc = data.get("location_id")
        if requested_loc not in (None, "") and str(requested_loc) != str(loc_id):
            return _err("邀请链接与所选办公室不一致", 400)
        source = _clean_source(invite_data.get("source"), "parent")
        requester_name = invite_data.get("name") or ""
        created_by = invite_data.get("by")
        advisor_name = invite_data.get("advisor_name") or ""
    else:
        loc_id, bad = _resolve_location(data.get("location_id"), active_only=True)
        if bad:
            return bad
        source = "parent"
        requester_name = ""
        created_by = None
        advisor_name = advisor
    if intake and not invite_data and data.get("family_booking") is not True:
        source = "internal"
        advisor_name = requester_name = advisor
    elif intake:
        advisor_name = advisor_name or advisor
    bad = _date_window_error(appt_time.date()) or _slot_error(loc_id, appt_time, public=True)
    if bad:
        return bad
    school = data.get("school") or ""
    notes = data.get("notes") or ""
    if not isinstance(school, str) or not isinstance(notes, str) or ((intake or early_decision) and len(notes) > 2000):
        return _err("学校或备注格式错误")
    if early_decision:
        notes = f"【2027 早申新年礼物】录取大学：{school.strip()}\n{notes}".rstrip()
    try:
        student_id, booking_id = _db.create_booking_with_student(
        student_name=name,
        appointment_time=appt_time,
        advisor_name=advisor_name,
        school=school.strip(),
        single_parent="" if early_decision else _booking_single_parent(data.get("single_parent")),
        notes=notes,
        location_id=loc_id,
        match_existing=False,
        capacity=SLOT_CAPACITY,
        source=source,
        requester_name=requester_name,
        created_by=created_by,
        invite_token=invite or None,
        **intake_fields,
        )
    except _db.SlotUnavailable as e:
        if invite and _db.get_booking_by_invite(invite):
            return _err("该邀请链接已预约过，请联系顾问", 409)
        return _slot_race_error(e, public=True)
    except IntegrityError:
        if invite and _db.get_booking_by_invite(invite):
            return _err("该邀请链接已预约过，请联系顾问", 409)
        raise
    feishu_notify.notify_booking(booking_id, "created")
    result = {"ok": True, "booking_id": booking_id, "student_id": student_id}
    if intake and not invite and source == "internal":
        created_at = _db.booking_signup_created_at(booking_id)
        if created_at:
            result["registration_token"] = booking_signup.grant(booking_id, created_at)
    response = jsonify(result)
    response.headers["Cache-Control"] = "no-store"
    return response


@bp.route("/api/booking/signup", methods=["POST"])
def api_booking_signup():
    if is_authenticated():
        return _err("你已登录，可以直接打开我的预约。", 409)
    if not rate_check(12, scope="booking-signup"):
        return _err("操作过于频繁，请稍后重试。", 429)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _err("请填写注册信息。")
    receipt = booking_signup.read_grant(data.get("receipt"))
    if not receipt:
        return _err("注册链接已失效，请使用新的预约回执。", 400)
    identifier = booking_signup.signup_identifier(data.get("identifier"))
    if not identifier:
        return _err("请输入有效的公司邮箱或手机号码。")
    password = data.get("password")
    if not isinstance(password, str) or not 8 <= len(password) <= 128:
        return _err("请设置 8–128 个字符的密码。")
    booking_id, created_at = receipt
    try:
        user_id = _db.finish_booking_signup(booking_id, created_at, identifier, password)
    except _db.BookingChangeError as exc:
        return _err(str(exc), exc.status)
    except IntegrityError:
        return _err("这个账号无法重复注册，请登录已有账号。", 409)
    start_staff_session(_db.get_user_by_id(user_id))
    return jsonify(ok=True, next="/booking?mine=1")


@bp.route("/admin/bookings")
@bp.route("/tools/bookings")
@role_required('admin', 'advisor')
def admin_bookings_page():
    return render_template("admin_bookings.html", nav_active="tools.bookings")


@bp.route("/api/bookings")
@admin_required
def api_bookings():
    status = request.args.get("status")
    bookings = _db.get_bookings(status=status)
    scope = _advisor_scope()
    if scope is not None:
        bookings = [b for b in bookings if scope and (b.get("advisor_name") or "") == scope]
    if not can_see_full():
        for b in bookings:
            b["student_email"] = ""
            b["student_phone"] = ""
    role = current_user()["role"]
    for booking in bookings:
        booking.update(_booking_actions(booking, role))
    return jsonify({"ok": True, "bookings": bookings})


@bp.route("/api/booking/<int:booking_id>/complete", methods=["POST"])
@admin_required
def api_booking_complete(booking_id):
    try:
        sid, changed = _db.complete_booking(booking_id)
        if changed:
            feishu_notify.notify_booking(booking_id, "completed")
        return jsonify({"ok": True, "student_id": sid})
    except _db.BookingChangeError as exc:
        return _err(str(exc), exc.status)


def _change_booking(booking_id, *, remove=False):
    user = current_user()
    is_admin = user["role"] == "admin"
    try:
        changed = _db.change_booking(booking_id, remove=remove, actor_id=user["user_id"],
                                     advisor_scope=None if is_admin else _advisor_scope(),
                                     is_admin=is_admin)
    except _db.BookingChangeError as exc:
        return _err(str(exc), exc.status)
    if changed:
        current_app.logger.warning("booking %s id=%s operator=%s",
                                "deleted" if remove else "cancelled", booking_id, user["user_id"])
        if not remove:
            feishu_notify.notify_booking(booking_id, "cancelled")
    return jsonify(ok=True)


@bp.route("/api/booking/<int:booking_id>/cancel", methods=["POST"])
@role_required("admin", "advisor")
@_csrf_required
def api_booking_cancel(booking_id):
    return _change_booking(booking_id)


@bp.route("/api/bookings/cancelled")
@role_required("admin")
def api_cancelled_bookings():
    loc_id, bad = _resolve_location(request.args.get("loc"), active_only=False)
    if bad:
        return bad
    try:
        start = date.fromisoformat(request.args.get("start", ""))
        bookings = _db.get_week_bookings(loc_id, start, cancelled=True)
    except (ValueError, OverflowError):
        return _err("日期格式错误")
    return jsonify(ok=True, bookings=[{
        "id": b["id"], "student_name": b["student_name"],
        "appointment_time": b["appointment_time"].isoformat(),
    } for b in bookings])


# ---------------------------------------------------------------------------
# Availability management
# ---------------------------------------------------------------------------
@bp.route("/api/bookings/week")
@admin_required
def api_bookings_week():
    """某办公室一周 7 天 x 14 时段。顾问只看到自己学生的姓名，计数含全部。"""
    loc_id, bad = _resolve_location(request.args.get("loc"), active_only=False)
    if bad:
        return bad
    now = _booking_now()
    start_str = request.args.get("start", "")
    if start_str:
        try:
            start = date.fromisoformat(start_str)
        except ValueError:
            return _err("日期格式错误")
    else:
        today = now.date()
        start = today - timedelta(days=today.weekday())
    avail = _db.get_availability_range(start, start + timedelta(days=6), loc_id)
    bookings = _db.get_week_bookings(loc_id, start)
    capacities, free = _db.office_schedule(start, start + timedelta(days=6), loc_id)
    scope = _advisor_scope()
    cells = []
    for i in range(7):
        d = start + timedelta(days=i)
        open_map = {e["time_slot"]: e["is_available"] for e in avail.get(d.isoformat(), [])}
        for t in _db.TIME_SLOTS:
            here = [b for b in bookings
                    if b["appointment_time"].date() == d and b["appointment_time"].strftime("%H:%M") == t]
            visible = here if scope is None else [
                b for b in here if scope and (b.get("advisor_name") or "") == scope]
            slot_dt = datetime.combine(d, datetime.strptime(t, "%H:%M").time())
            cell_capacity = capacities.get(d.isoformat(), {}).get(t, SLOT_CAPACITY)
            cells.append({
                "date": d.isoformat(),
                "time": t,
                "closed": not open_map.get(t, True),
                "past": slot_dt < now,
                "count": len(here),
                "capacity": cell_capacity,
                "assessors": free.get((d, t), []),
                "bookings": [{"id": b["id"], "student_name": b["student_name"],
                              "student_code": b["student_code"], "status": b["status"],
                              "assessor_id": b.get("assessor_id"),
                              "assessor_name": b.get("assessor_name") or ""}
                             for b in visible],
            })
    loc = _db.get_location(loc_id)
    return jsonify({"ok": True, "start": start.isoformat(), "capacity": SLOT_CAPACITY,
                    "location": {"id": loc["id"], "name": loc["name"], "staffed": _db.team_scheduling(),
                                 "updated_at": loc["updated_at"]},
                    "slots": cells})


@bp.route("/api/bookings/staff", methods=["POST"])
@role_required("admin", "advisor", "front", "booking")
@_csrf_required
def api_booking_staff():
    """员工代约：student_code 关联已有学生，或 new_name 新建学生。"""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _err("预约参数错误")
    user = current_user()
    created_by = user["user_id"]
    front = user["role"] == "front"
    request_id = data.get("request_id")
    if request_id is not None:
        try:
            request_id = str(UUID(request_id))
        except (AttributeError, TypeError, ValueError):
            return _err("预约请求编号无效")

    code = data.get("student_code") or ""
    new_name = data.get("new_name") or ""
    if not isinstance(code, str) or not isinstance(new_name, str):
        return _err("学生参数错误")
    code, new_name = code.strip(), new_name.strip()
    if user["role"] in ("front", "booking") and code:
        return _err("已有档案的学生请由导师预约", 403)
    if bool(code) == bool(new_name) or len(new_name) > 100:
        return _err("请选择已有学生，或填写新学生姓名（最多 100 字）")
    loc_id, bad = _staff_create_location(user, data.get("location_id"))
    if bad:
        return bad
    appt_time, bad = _parse_appt(data)
    if bad:
        return bad
    source = _clean_source(str(data.get("source") or ""), "internal")
    if front and source not in ("internal", "walk_in"):
        source = "internal"
    scope = None if user["role"] in ("admin", "front", "booking") else _advisor_scope()
    student = _db.get_student_by_code(code) if code else None
    if code and not student:
        return _err("找不到该学生", 404)
    if student and scope is not None and (not scope or (student.get("advisor_name") or "") != scope):
        return _err("无权访问该学生", 403)

    intake_fields, bad = _booking_intake_fields(data, contact_required=user["role"] == "booking")
    if bad:
        return bad

    def receipt(booking_id):
        booking = _db.get_booking_detail(booking_id)
        if not booking:
            return _err("预约已删除", 409)
        return jsonify(ok=True, booking_id=booking_id, source=booking["source"],
                       source_label=_source_label(booking["source"]), booking={
                           key: booking[key] for key in ("student_name", "appointment_date",
                                                        "appointment_slot", "location_name", "status")
                       })

    def replay():
        existing = _db.get_staff_booking_by_request(created_by, request_id) if request_id else None
        if not existing:
            return None
        booking = _db.get_booking_detail(existing["booking_id"])
        if not booking:
            return _err("预约已删除", 409)
        if (booking["location_id"] != loc_id or booking["appointment_time"] != appt_time.isoformat()
                or booking["source"] != source
                or (student and booking["student_id"] != student["id"])
                or (not student and booking["student_name"] != new_name)
                or any(booking[key] != value for key, value in intake_fields.items())):
            return _err("预约请求编号已用于其他预约", 409)
        return receipt(booking["id"])

    previous = replay()
    if previous is not None:
        return previous
    bad = _date_window_error(appt_time.date()) or _slot_error(loc_id, appt_time)
    if bad:
        return replay() or bad
    advisor = data.get("advisor_name")
    if advisor is not None and (not isinstance(advisor, str) or not advisor.strip() or len(advisor.strip()) > 100):
        return _err("请填写顾问姓名（最多 100 字）")
    advisor = advisor.strip() if advisor is not None else ""
    requester = (str(data.get("requester_name") or "").strip() if not front else "")
    school = data.get("school")
    notes = data.get("notes", "")
    if ((school is not None and (not isinstance(school, str) or len(school) > 200))
            or not isinstance(notes, str) or len(notes) > 2000):
        return _err("学校或备注格式错误")
    family_status = data.get("single_parent", student.get("single_parent") if student else None)
    shared = dict(appointment_time=appt_time, location_id=loc_id, capacity=SLOT_CAPACITY,
                  source=source, requester_name=advisor or requester or user.get("display_name") or "",
                  created_by=created_by, staff_request_id=request_id, notes=notes.strip(),
                  single_parent=_booking_single_parent(family_status), **intake_fields)
    try:
        if student:
            booking_id = _db.add_booking(
                student_name=student["name"], advisor_name=advisor or student.get("advisor_name") or "",
                school=school.strip() if school is not None else student.get("school") or "",
                student_id=student["id"], **shared)
        else:
            _, booking_id = _db.create_booking_with_student(
                student_name=new_name, advisor_name=advisor or scope or "", school=(school or "").strip(),
                match_existing=False, **shared)
    except _db.BookingChangeError as exc:
        return _err(str(exc), exc.status)
    except (_db.SlotUnavailable, IntegrityError) as exc:
        previous = replay()
        if previous is not None:
            return previous
        if isinstance(exc, _db.SlotUnavailable):
            return _slot_race_error(exc)
        raise
    feishu_notify.notify_booking(booking_id, "created")
    return receipt(booking_id)


@bp.route("/api/bookings/staff/<int:booking_id>", methods=["PATCH", "POST"])
@role_required("admin", "advisor", "front", "booking")
@_csrf_required
def api_manage_own_booking(booking_id):
    user = current_user()
    fields = {}
    if request.method == "PATCH":
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return _err("预约参数错误")
        if not data.get("location_id"):
            return _err("请选择办公室")
        location_id, bad = _staff_create_location(user, data["location_id"])
        if bad:
            return bad
        appointment, bad = _parse_appt(data)
        if bad:
            return bad
        bad = _date_window_error(appointment.date())
        if bad:
            return bad
        if appointment.strftime("%H:%M") not in _db.TIME_SLOTS or appointment.second or appointment.microsecond:
            return _err("时间不在可预约时段内")
        notes = data.get("notes")
        original = data.get("original")
        if not isinstance(notes, str) or len(notes) > 2000 or not isinstance(original, list) or len(original) != 3:
            return _err("预约参数错误")
        fields = dict(location_id=location_id, appointment=appointment, original=tuple(original),
                      notes=notes.strip(), capacity=SLOT_CAPACITY)
    try:
        changed = _db.manage_own_booking(booking_id, user["user_id"], _booking_now(),
                                         office_ids=_owned_offices(user), **fields)
    except _db.BookingChangeError as exc:
        return _err(str(exc), exc.status)
    except _db.SlotUnavailable as exc:
        return _slot_race_error(exc, public=True)
    if changed:
        current_app.logger.warning("booking %s id=%s operator=%s",
                                   "rescheduled" if fields else "cancelled", booking_id, user["user_id"])
        if request.method == "POST":
            feishu_notify.notify_booking(booking_id, "cancelled")
    return jsonify(ok=True, booking_id=booking_id)


@bp.route("/api/handoff/bookings")
@role_required('admin', 'advisor', 'front')
def api_handoff_bookings():
    """当日预约交接列表。前台只看到自己办公室，且只返回当日。"""
    import questionnaire_store as _qs
    user = current_user()
    role = user.get("role")
    day = _booking_now().date()
    loc_id = None
    front_offices = []
    if role == "front":
        front_offices = _db.list_user_office_ids(user.get("user_id") or 0)
        if not front_offices:
            return _err("当前账号未配置办公室", 403)
        loc_id = front_offices[0]
    else:
        raw = (request.args.get("date") or "").strip()
        if raw:
            try:
                day = date.fromisoformat(raw)
            except ValueError:
                return _err("日期格式错误")
        raw_loc = (request.args.get("loc") or "").strip()
        if raw_loc:
            loc_id, bad = _resolve_location(raw_loc, active_only=False)
            if bad:
                return bad
    if role == "front" and len(front_offices) > 1:
        bookings = _db.get_bookings_for_date(day, None)
        bookings = [b for b in bookings if b.get("location_id") in front_offices]
    else:
        bookings = _db.get_bookings_for_date(day, loc_id)
    scope = _advisor_scope()
    if role != "front" and scope is not None:
        bookings = [b for b in bookings if b.get("advisor_name") == scope]
    for b in bookings:
        acct = _qs.get_student_account(b["student_id"]) if b.get("student_id") else None
        b["source_label"] = _source_label(b.get("source") or "")
        b["account"] = {"exists": bool(acct), "username": (acct or {}).get("username") or ""}
    return jsonify({"ok": True, "date": day.isoformat(), "bookings": bookings})


@bp.route("/api/booking/<int:booking_id>/handoff")
@role_required('admin', 'advisor', 'front')
def api_booking_handoff(booking_id):
    booking = _db.get_booking_detail(booking_id)
    if not booking:
        return _err("预约不存在", 404)
    denied = _handoff_forbidden(booking)
    if denied:
        return denied
    response = jsonify(ok=True, booking=_handoff_payload(booking))
    response.headers["Cache-Control"] = "private, no-store"
    return response


@bp.route("/api/booking/<int:booking_id>/handoff/account", methods=["POST"])
@role_required('admin', 'advisor', 'front')
def api_booking_handoff_account(booking_id):
    """生成/复用该预约学生的 Y4 账号；重试始终返回同一账号。"""
    import questionnaire_store as _qs
    booking = _db.get_booking_detail(booking_id)
    if not booking:
        return _err("预约不存在", 404)
    denied = _handoff_forbidden(booking)
    if denied:
        return denied
    if not booking.get("student_id"):
        return _err("该预约尚未关联学生", 400)
    result = _qs.ensure_student_account(booking["student_id"])
    return jsonify({
        "ok": True,
        "booking_id": booking_id,
        "student_id": booking["student_id"],
        "student_code": booking.get("student_code") or "",
        "username": result["username"],
        "password": result.get("password"),
        "created": bool(result.get("created")),
        "portal_url": "/student/login",
    })


@bp.route("/api/booking/<int:booking_id>/handoff/reset", methods=["POST"])
@role_required('admin', 'advisor', 'front')
def api_booking_handoff_reset(booking_id):
    """重置该预约学生密码；账号与预约/学生的关联不变。"""
    import questionnaire_store as _qs
    booking = _db.get_booking_detail(booking_id)
    if not booking:
        return _err("预约不存在", 404)
    denied = _handoff_forbidden(booking)
    if denied:
        return denied
    if not booking.get("student_id"):
        return _err("该预约尚未关联学生", 400)
    result = _qs.reset_student_password(booking["student_id"])
    if not result.get("ok"):
        return _err(result.get("error") or "重置失败", 400)
    return jsonify({"ok": True, "booking_id": booking_id,
                    "student_id": booking["student_id"],
                    "username": result["username"], "password": result["password"],
                    "created": False, "portal_url": "/student/login"})


def _admin_office_allowed(office_id):
    offices = _db.list_user_office_ids(current_user()["user_id"])
    return not offices or office_id in offices


def _management_location(raw):
    offices = _db.list_user_office_ids(current_user()["user_id"])
    if raw in (None, ""):
        if len(offices) > 1:
            return None, _err("请选择办公室")
        if offices:
            raw = offices[0]
    office, bad = _resolve_location(raw, active_only=True)
    if not bad and offices and office not in offices:
        return None, _err("无权管理该办公室", 403)
    return office, bad


@bp.route("/api/booking/<int:booking_id>/assessor-candidates")
@role_required('admin')
def api_booking_assessor_candidates(booking_id):
    booking = _db.get_booking_detail(booking_id)
    if not booking:
        return _err("预约不存在", 404)
    if not _admin_office_allowed(booking["location_id"]):
        return _err("无权管理该办公室", 403)
    return jsonify({"ok": True, "candidates": _db.get_assessor_candidates(booking)})


@bp.route("/api/booking/<int:booking_id>/assign", methods=["POST"])
@role_required('admin')
def api_booking_assign(booking_id):
    data = request.get_json(force=True, silent=True) or {}
    try:
        assessor_id = int(data.get("assessor_id"))
    except (TypeError, ValueError):
        return _err("请选择测评师")
    booking = _db.get_booking_detail(booking_id)
    if not booking:
        return _err("预约不存在", 404)
    if not _admin_office_allowed(booking["location_id"]):
        return _err("无权管理该办公室", 403)
    try:
        _db.assign_booking_assessor(booking_id, assessor_id,
                                    office_ids=_db.list_user_office_ids(current_user()["user_id"]))
    except ValueError as e:
        return _err(str(e), 409 if "已有" in str(e) else 400)
    return jsonify({"ok": True, "booking": _db.get_booking_detail(booking_id)})


@bp.route("/api/assessor/availability", methods=["GET", "POST"])
@role_required('admin', 'advisor')
def api_assessor_availability():
    """测评师维护自己在已授权办公室的可约时段。"""
    user = _db.get_user_by_id(current_user().get("user_id") or 0)
    if not user or not user.get("is_assessor"):
        return _err("当前账号不是测评师", 403)
    if request.method == "POST" and user["role"] == "admin" and _db.team_scheduling():
        return _err("请在 My availability 中修改个人排班", 409)
    authorized = set(_db.list_user_office_ids(user["id"]))
    offices = [{"id": l["id"], "name": l["name"]}
               for l in _db.list_locations(active_only=True) if l["id"] in authorized]
    office_ids = [office["id"] for office in offices]
    if not office_ids:
        return _err("当前账号未配置启用的办公室", 403)

    def pick_location(raw):
        if raw in (None, ""):
            return (office_ids[0] if len(office_ids) == 1 else None), None
        try:
            loc_id = int(raw)
        except (TypeError, ValueError):
            return None, _err("办公室参数错误")
        if loc_id not in office_ids:
            return None, _err("无权使用该办公室", 403)
        return loc_id, None

    if request.method == "GET":
        raw = (request.args.get("start") or "").strip()
        try:
            start = date.fromisoformat(raw) if raw else _booking_now().date()
        except ValueError:
            return _err("日期格式错误")
        try:
            days = min(max(int(request.args.get("days") or 14), 1), 31)
        except ValueError:
            days = 14
        loc_id, bad = pick_location(request.args.get("location_id"))
        if bad:
            return bad
        if loc_id is None:
            primary = user.get("office_id")
            loc_id = primary if primary in office_ids else office_ids[0]
        return jsonify({
            "ok": True,
            "start": start.isoformat(),
            "days": days,
            "time_slots": list(_db.TIME_SLOTS),
            "office_id": loc_id,
            "offices": offices,
            "requires_office": len(offices) > 1,
            "default_available": not _db.team_scheduling() and _db.assessor_default_available(user["username"]),
            "availability": _db.list_assessor_availability(
                user["id"], start, days, loc_id),
        })
    data = request.get_json(force=True, silent=True)
    if not isinstance(data, dict):
        return _err("请求格式错误")
    try:
        day = date.fromisoformat(str(data.get("date") or ""))
    except ValueError:
        return _err("日期格式错误")
    slots = data.get("slots", [])
    if not isinstance(slots, list):
        return _err("slots 格式错误")
    loc_id, bad = pick_location(data.get("location_id"))
    if bad:
        return bad
    if loc_id is None:
        return _err("请选择办公室")
    try:
        _db.set_assessor_availability(user["id"], loc_id, day, slots)
    except PermissionError as e:
        return _err(str(e), 403)
    except ValueError as e:
        return _err(str(e))
    return jsonify({"ok": True, "date": day.isoformat(), "office_id": loc_id,
                    "availability": _db.list_assessor_availability(user["id"], day, 1, loc_id)})


@bp.route("/api/availability")
def api_get_availability():
    """Public availability for a date, with selectable status and no staffing counts."""
    date_str = request.args.get("date", "")
    if not date_str:
        return jsonify({"ok": False, "error": "请指定日期"}), 400
    try:
        date_val = date.fromisoformat(date_str)
    except ValueError:
        return jsonify({"ok": False, "error": "日期格式错误"}), 400
    loc_id, bad = _resolve_location(request.args.get("loc"), active_only=True)
    if bad:
        return bad
    return _available_date(date_val, loc_id)


def _available_date(date_val, loc_id):
    exclude = None
    if "edit" in request.args:
        user = current_user() if is_authenticated() else {}
        bid = request.args.get("edit", type=int)
        if not bid or user.get("role") not in ("admin", "advisor", "front", "booking"):
            abort(403)
        rows = _db.staff_bookings(user["user_id"], booking_id=bid)
        if not rows or not _may_manage_own_booking(rows[0], _booking_now(), _owned_offices(user)):
            abort(403)
        if rows[0]["location_id"] == loc_id and rows[0]["appointment_time"].date() == date_val:
            exclude = rows[0]
    return jsonify(ok=True, date=date_val.isoformat(), location_id=loc_id,
                   slots=_availability_slots(date_val, loc_id, exclude))


def _availability_slots(date_val, loc_id, exclude=None):
    entries = _db.get_availability(date_val, loc_id)
    booking_counts = _db.get_slot_booking_counts(date_val, loc_id)
    if exclude:
        original = exclude["appointment_time"].strftime("%H:%M")
        booking_counts[original] = max(0, booking_counts.get(original, 0) - 1)
    capacities = _db.office_schedule(date_val, date_val, loc_id,
                                    exclude_id=exclude["id"] if exclude else None)[0][date_val.isoformat()]
    # Build full slot list: no record = available (admin closes slots manually)
    all_slots = []
    available_map = {e["time_slot"]: e["is_available"] for e in entries}
    for ts in _db.TIME_SLOTS:
        capacity = capacities.get(ts, SLOT_CAPACITY)
        is_open = available_map.get(ts, True) and capacity > 0
        booked = booking_counts.get(ts, 0)
        is_av = is_open and booked < capacity
        all_slots.append({
            "time_slot": ts,
            "is_available": is_av,
            "is_open": is_open,
        })
    return all_slots


@bp.route("/api/availability/month")
def api_availability_month():
    """Public day-level availability for the booking window."""
    return _availability_month(public=True)


@bp.route("/api/bookings/availability/month")
@role_required("admin", "advisor")
def api_internal_availability_month():
    """Preserve legacy internal calendar counts."""
    return _availability_month(public=False)


def _open_days(loc_id, start, end):
    calendar = _db.get_availability_range(start, end, loc_id)
    counts = _db.get_booking_counts_range(start, end, loc_id)
    capacities = _db.slot_capacity_range(start, end, loc_id, SLOT_CAPACITY)
    result = {}
    for day, limits in capacities.items():
        closed = {r["time_slot"] for r in calendar.get(day, ()) if not r["is_available"]}
        result[day] = any(t not in closed and counts.get(day, {}).get(t, 0) < limit
                          for t, limit in limits.items())
    return result


def _availability_month(*, public):
    loc_id, bad = _resolve_location(request.args.get("loc"), active_only=True)
    if bad:
        return bad
    today = _booking_now().date()
    end = today + timedelta(days=BOOKING_MAX_DAYS_AHEAD)
    response = {"ok": True, "location_id": loc_id, "start": today.isoformat(), "end": end.isoformat()}
    if public:
        response["open_days"] = _open_days(loc_id, today, end)
    else:
        response.update(data=_db.get_availability_range(today, end, loc_id),
                        bookings=_db.get_booking_counts_range(today, end, loc_id),
                        capacity=_db.slot_capacity_range(today, end, loc_id, SLOT_CAPACITY))
    return jsonify(response)


@bp.route("/api/availability", methods=["POST"])
@role_required('admin')
def api_set_availability():
    """Batch set availability for a date. Admin only.
    Body: {"date": "YYYY-MM-DD", "slots": [{"time_slot": "09:00", "is_available": true}, ...],
           "location_id": optional, default 上海}
    """
    data = request.get_json(force=True)
    date_str = data.get("date", "")
    slots = data.get("slots", [])
    if not date_str:
        return jsonify({"ok": False, "error": "请指定日期"}), 400
    try:
        date_val = date.fromisoformat(date_str)
    except ValueError:
        return jsonify({"ok": False, "error": "日期格式错误"}), 400
    loc_id, bad = _management_location(data.get("location_id"))
    if bad:
        return bad
    _db.batch_set_availability(date_val, slots, loc_id)
    return jsonify({"ok": True})


@bp.route("/api/availability/bulk", methods=["POST"])
@role_required('admin')
def api_availability_bulk():
    """Body: {"location_id", "changes": [{"date","time","open"}]}。
    有预约的时段不能关闭 → refused；其余生效。"""
    data = request.get_json(force=True, silent=True) or {}
    loc_id, bad = _management_location(data.get("location_id"))
    if bad:
        return bad
    raw = data.get("changes")
    if not isinstance(raw, list) or len(raw) > 1000:
        return _err("参数错误")
    changes = []
    for ch in raw:
        try:
            d = date.fromisoformat(str(ch["date"]))
            t = str(ch["time"])
            want = ch["open"]
        except (KeyError, TypeError, ValueError):
            return _err("参数错误")
        if t not in _db.TIME_SLOTS or not isinstance(want, bool):
            return _err("参数错误")
        changes.append({"date": d, "time": t, "open": want})
    refused = _db.bulk_set_availability(loc_id, changes)
    return jsonify({"ok": True, "refused": refused})


@bp.route("/api/booking/<int:booking_id>", methods=["DELETE"])
@role_required("admin")
@_csrf_required
def api_delete_booking(booking_id):
    return _change_booking(booking_id, remove=True)


PROMPT_VERSIONS_DIR = BASE_DIR / "prompts" / "versions"
PROMPT_VERSIONS_DIR.mkdir(parents=True, exist_ok=True)


def _get_next_prompt_version() -> int:
    """Scan prompts/versions/ and return next version number."""
    existing = sorted(PROMPT_VERSIONS_DIR.glob("ai_interpreter_v*.md"))
    if not existing:
        return 1
    nums = []
    for f in existing:
        try:
            n = int(f.stem.split("_v")[1])
            nums.append(n)
        except (ValueError, IndexError):
            pass
    return max(nums) + 1 if nums else 1


@bp.route("/prompt-lab")
@bp.route("/tools/prompt-lab")
@role_required('admin')
def prompt_lab_page():
    """Prompt iteration test bench."""
    return render_template("prompt_lab.html", nav_active="tools.prompt-lab")


@bp.route("/internal")
@bp.route("/tools/internal")
@role_required('admin', 'advisor')
def internal_download_page():
    """内部下载页：有效评价 qualification + 协议下载（生产版，不含 prompt 迭代工具）。"""
    return render_template("internal.html", nav_active="tools.internal")


@bp.route("/api/prompt-lab/run", methods=["POST"])
@role_required('admin')
def prompt_lab_run():
    """Run AI interpretation using current prompt + report_data.json."""
    import urllib.request as _ureq
    import time as _time

    data = request.get_json(force=True)
    user_message = (data.get("message") or "请给出这份 Y4 报告的完整解读").strip()

    # 1) Read prompt
    prompt_path = BASE_DIR / "prompts" / "ai_interpreter.md"
    system_prompt = prompt_path.read_text(encoding="utf-8") if prompt_path.exists() else "你是测评解读助手。"

    # 2) Read report data
    report_path = DATA_DIR / "report_data.json"
    if not report_path.exists():
        return jsonify({"ok": False, "error": "没有测试数据 (report_data.json 不存在)"}), 400

    report_data = json.loads(report_path.read_text(encoding="utf-8"))
    schema_items = report_data.get("schema_124", [])
    student = report_data.get("student", {})
    context = _build_y4_interpret_context(schema_items, student)

    # 3) Build messages
    messages = [
        {"role": "system", "content": system_prompt + "\n\n以下是 Y4 有效评价数据：\n" + context},
        {"role": "user", "content": user_message},
    ]

    # 4) Call DashScope
    dashscope_key = os.environ.get("DASHSCOPE_API_KEY", extract.DEFAULT_DASHSCOPE_KEY).strip()
    url = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
    payload = json.dumps({
        "model": os.environ.get("AI_TEXT_MODEL", "qwen-plus"),
        "messages": messages,
        "temperature": float(os.environ.get("AI_TEMPERATURE", "0.3")),
        "max_tokens": 8192,
    }).encode("utf-8")
    req = _ureq.Request(
        url, data=payload,
        headers={"Authorization": f"Bearer {dashscope_key}",
                 "Content-Type": "application/json"},
        method="POST",
    )
    t0 = _time.time()
    try:
        with urlopen_with_retry(req, timeout=120) as resp:
            result = json.loads(resp.read().decode("utf-8"))
        reply = _finalize_y4_interpretation(
            result["choices"][0]["message"]["content"], dashscope_key)
        tokens_used = result.get("usage", {}).get("total_tokens", 0)
        elapsed_ms = int((_time.time() - t0) * 1000)
        return jsonify({"ok": True, "reply": reply, "tokens": tokens_used, "time_ms": elapsed_ms})
    except Exception as exc:
        return jsonify({"ok": False, "error": f"AI 调用失败（已自动重试，仍失败）: {exc}"}), 500


@bp.route("/api/prompt-lab/iterate", methods=["POST"])
@role_required('admin')
def prompt_lab_iterate():
    """Auto-modify prompt based on user feedback, then return new prompt."""
    import urllib.request as _ureq

    data = request.get_json(force=True)
    feedback = (data.get("feedback") or "").strip()
    rating = data.get("rating", 3)
    last_output = (data.get("last_output") or "").strip()

    if not feedback:
        return jsonify({"ok": False, "error": "反馈不能为空"}), 400

    # 1) Read current prompt
    prompt_path = BASE_DIR / "prompts" / "ai_interpreter.md"
    current_prompt = prompt_path.read_text(encoding="utf-8") if prompt_path.exists() else ""

    # 2) Save current version
    version_num = _get_next_prompt_version()
    old_version_path = PROMPT_VERSIONS_DIR / f"ai_interpreter_v{version_num}.md"
    old_version_path.write_text(current_prompt, encoding="utf-8")

    # 3) Build meta-prompt for AI to improve the prompt
    meta_prompt = f"""你是一个 prompt 优化专家。你需要根据用户的反馈，修改 Y4 测评解读的 system prompt。

以下是当前用于 Y4 测评解读的 system prompt：
---
{current_prompt}
---

以下是用户对这个 prompt 生成输出的反馈：
评分：{rating}/5
反馈：{feedback}

上次 AI 的输出（供参考）：
---
{last_output[:3000]}
---

请根据用户反馈，修改上面的 system prompt。
要求：
- 只修改需要改进的部分，保留好的部分
- 输出完整的修改后的 prompt（不是 diff，不是解释，直接输出 prompt 全文）
- 保持 Y4 四维框架（心力/精力/学习力/生涯力）作为唯一语言体系
- 保持指标编号引用规范
- 不要加任何前缀说明或后缀解释"""

    messages = [{"role": "user", "content": meta_prompt}]

    # 4) Call DashScope to get improved prompt
    dashscope_key = os.environ.get("DASHSCOPE_API_KEY", extract.DEFAULT_DASHSCOPE_KEY).strip()
    url = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
    payload = json.dumps({
        "model": os.environ.get("AI_TEXT_MODEL", "qwen-plus"),
        "messages": messages,
        "temperature": 0.3,
        "max_tokens": 8192,
    }).encode("utf-8")
    req = _ureq.Request(
        url, data=payload,
        headers={"Authorization": f"Bearer {dashscope_key}",
                 "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen_with_retry(req, timeout=120) as resp:
            result = json.loads(resp.read().decode("utf-8"))
        new_prompt = result["choices"][0]["message"]["content"].strip()

        # 5) Write new prompt
        prompt_path.write_text(new_prompt, encoding="utf-8")

        # 6) Simple diff: find first and last differing lines
        old_lines = current_prompt.split("\n")
        new_lines = new_prompt.split("\n")
        diff_parts = []
        max_compare = min(len(old_lines), len(new_lines))
        first_diff = None
        last_diff = None
        for i in range(max_compare):
            if old_lines[i] != new_lines[i]:
                if first_diff is None:
                    first_diff = i
                last_diff = i
        if first_diff is not None:
            start = max(0, first_diff - 2)
            end = min(max_compare, last_diff + 3)
            diff_parts.append(f"改动区域（第 {start+1}-{end} 行附近）：")
            for i in range(start, end):
                marker = "→" if old_lines[i] != new_lines[i] else " "
                if old_lines[i] != new_lines[i]:
                    diff_parts.append(f"  {marker} 旧: {old_lines[i][:80]}")
                    diff_parts.append(f"  {marker} 新: {new_lines[i][:80]}")
        if len(new_lines) != len(old_lines):
            diff_parts.append(f"\n行数变化：{len(old_lines)} → {len(new_lines)}")
        diff_summary = "\n".join(diff_parts) if diff_parts else "无明显差异"

        return jsonify({
            "ok": True,
            "old_prompt": current_prompt,
            "new_prompt": new_prompt,
            "diff": diff_summary,
            "version": version_num,
        })
    except Exception as exc:
        return jsonify({"ok": False, "error": f"Prompt 迭代失败: {exc}"}), 500


@bp.route("/api/prompt-lab/save", methods=["POST"])
@role_required('admin')
def prompt_lab_save():
    """Manually save edited prompt."""
    data = request.get_json(force=True)
    prompt_text = data.get("prompt", "").strip()
    if not prompt_text:
        return jsonify({"ok": False, "error": "Prompt 不能为空"}), 400

    # Save old version first
    prompt_path = BASE_DIR / "prompts" / "ai_interpreter.md"
    if prompt_path.exists():
        version_num = _get_next_prompt_version()
        old_version_path = PROMPT_VERSIONS_DIR / f"ai_interpreter_v{version_num}.md"
        old_version_path.write_text(prompt_path.read_text(encoding="utf-8"), encoding="utf-8")

    prompt_path.write_text(prompt_text, encoding="utf-8")
    return jsonify({"ok": True})


@bp.route("/api/prompt-lab/prompt", methods=["GET"])
@role_required('admin')
def prompt_lab_get_prompt():
    """Get current prompt text."""
    prompt_path = BASE_DIR / "prompts" / "ai_interpreter.md"
    content = prompt_path.read_text(encoding="utf-8") if prompt_path.exists() else ""
    return jsonify({"ok": True, "prompt": content})
@bp.route("/api/prompt-lab/evaluation")
@role_required('admin')
def prompt_lab_evaluation():
    """返回 report_data.json 的有效评价视图数据点。"""
    report_path = DATA_DIR / "report_data.json"
    if not report_path.exists():
        return jsonify({"ok": False, "error": "没有测试数据 (report_data.json 不存在)"}), 400
    report_data = json.loads(report_path.read_text(encoding="utf-8"))
    schema_items = report_data.get("schema_124", [])
    student = report_data.get("student", {}) or {}
    items, summary, mapping_done, per_code_opts = _build_qualification_view(schema_items)
    return jsonify({"ok": True, "items": items, "student": student, "summary": summary,
                    "mapping_done": mapping_done, "mapping_total": len(items),
                    "data_bias_options": _eval_rules.DATA_BIAS_OPTIONS,
                    "per_code_eval_options": per_code_opts})
@bp.route("/api/prompt-lab/evaluation/download", methods=["POST"])
@role_required('admin')
def prompt_lab_evaluation_download():
    """下载 AI→AI 传递协议 Markdown（Phase 1）。

    入参: {items: [{code,label,raw_value,eval_value,dimension,unit,eval_source,note}],
           include_raw: bool, interpretation: str(可选)}
    """
    import io as _io
    data = request.get_json(force=True)
    items = data.get("items", [])
    include_raw = bool(data.get("include_raw", False))
    interpretation = (data.get("interpretation") or "").strip()

    # 取 student 信息
    report_path = DATA_DIR / "report_data.json"
    student = {}
    if report_path.exists():
        student = json.loads(report_path.read_text(encoding="utf-8")).get("student", {}) or {}
    student_name = student.get("name") or "测试"

    md_text = _build_phase1_md_text(items, include_raw, interpretation, student, student_name)
    buf = _io.BytesIO(md_text.encode("utf-8"))
    safe_name = student_name.replace(" ", "").replace("/", "_")
    return send_file(buf, mimetype="text/markdown", as_attachment=True,
                     download_name=f"Y4报告_{safe_name}.md")
@bp.route("/api/prompt-lab/e4-mapping", methods=["GET"])
@role_required('admin', 'advisor')
def prompt_lab_e4_mapping_get():
    """返回用户指认的 Y4→E4 映射及框架常量。"""
    return jsonify({
        "ok": True,
        "mapping": _db.get_e4_mapping(),
        "dims": _eval_rules.E4_LABELS,
        "subcats": _eval_rules.E4_SUBCATS,
    })


@bp.route("/api/prompt-lab/e4-mapping", methods=["POST"])
@role_required('admin')
def prompt_lab_e4_mapping_save():
    """保存映射指认。body: {entries: [{code, e4_dims: [{e4_dim, e4_sub}, ...]}]}。

    e4_dims 为空列表表示清除该 code 的全部映射。
    e4_sub 可空（子类别为可选）。
    """
    data = request.get_json(force=True)
    entries = data.get("entries") or []
    cleaned = []
    for e in entries:
        code = str(e.get("code", "")).strip()
        if not code:
            continue
        dims = e.get("e4_dims") or []
        clean_dims = []
        for d in dims:
            dim = (d.get("e4_dim") or "").strip()
            if not dim:
                continue
            if dim not in _eval_rules.E4_DIMS:
                return jsonify({"ok": False, "error": f"未知 E4 维度: {dim}"}), 400
            sub = (d.get("e4_sub") or "").strip()
            # 子类别可选：如果填了，校验是否在预设列表里；不填也允许
            if sub and sub not in _eval_rules.E4_SUBCATS.get(dim, []):
                # 允许用户新建子类别（在 E4 框架线内），不报错
                pass
            clean_dims.append({"e4_dim": dim, "e4_sub": sub})
        cleaned.append({"code": code, "e4_dims": clean_dims})
    mapping = _db.save_e4_mapping(cleaned)
    return jsonify({"ok": True, "mapping": mapping})


@bp.route("/api/prompt-lab/e4/step1", methods=["POST"])
@role_required('admin')
def prompt_lab_e4_step1():
    """E4 工作流 Step1：数据整编（纯 Python，无 AI）。

    按 E4 框架 source of truth（维度→评估问题→指标）分组。
    框架未引用的指标归入 OTHER。
    """
    data = request.get_json(force=True)
    items = data.get("items", [])
    include_raw = bool(data.get("include_raw", False))

    vgroups, other_items, _dims_by_code = _eval_rules.evaluate_question_verdicts(items)

    groups: List[Dict[str, Any]] = []
    group_counts: Dict[str, int] = {d: 0 for d in _eval_rules.E4_DIMS}
    for g in vgroups:
        lines = [_format_e4_line(it, include_raw) for it in g["items"]]
        groups.append({"dim": g["dim"], "q": g["q"], "lines": lines, "verdict": g.get("verdict")})
        group_counts[g["dim"]] += len(g["items"])
    other_lines = [_format_e4_line(it, include_raw) for it in other_items]

    # 四类名单预览（干预/潜能 × 强/弱）
    list_placement = _determine_list_placement(items)

    return jsonify({
        "ok": True,
        "groups": groups,
        "other_lines": other_lines,
        "group_counts": group_counts,
        "unmapped_count": len(other_lines),
        "list_placement": list_placement,
    })


@bp.route("/api/prompt-lab/e4/step2", methods=["POST"])
@role_required('admin')
def prompt_lab_e4_step2():
    """E4 工作流 Step2：基于框架问题的 contextual 分析。

    数据按 E4 框架 source of truth 的「维度→评估问题→指标」组织。
    AI 的任务是逐一回答框架问题，并输出三段式综合（核心问题/可能失真·先观察/跟进线索与切入点）。
    """
    data = request.get_json(force=True)
    groups = data.get("groups") or []
    other_lines = data.get("other_lines") or []
    model = os.environ.get("E4_STEP2_MODEL", "qwen-flash")
    timeout = int(os.environ.get("E4_STEP_TIMEOUT", "180"))

    # 按维度+问题拼装数据（附 Python 规则的问题级判定）
    all_lines: List[str] = []
    current_dim = None
    for g in groups:
        dim = g.get("dim", "")
        if dim != current_dim:
            all_lines.append("")
            all_lines.append(f"## {_eval_rules.E4_LABELS.get(dim, dim)}")
            current_dim = dim
        q = g.get("q")
        if q:
            all_lines.append(f"问题：{q}")
        v = g.get("verdict")
        if v:
            cn = _eval_rules.verdict_label_cn(v.get("state"), v.get("items") or [])
            la = v.get("list_assignment") or ""
            la_seg = f" | 名单: {la}" if la else ""
            all_lines.append(f"问题判定（Python 规则，须以此为准绳）：{cn}{la_seg} | {v.get('summary', '')}")
        all_lines.extend(g.get("lines") or [])
        all_lines.append("")
    if other_lines:
        all_lines.append("## OTHER_VARIABLES（框架未引用）")
        all_lines.extend(other_lines)
        all_lines.append("")

    if not any(g.get("lines") for g in groups):
        return jsonify({"ok": True, "analyses": {d: "（无数据）" for d in _eval_rules.E4_DIMS},
                        "stats": [], "failed": [], "model": model, "full_analysis": ""})

    system = _e4_step2_system()
    user = ("【E4 框架数据（按维度和评估问题组织；问题下列出该问题涉及的指标数据）】\n"
            + "\n".join(all_lines))

    try:
        r = _dashscope_chat(
            [{"role": "system", "content": system},
             {"role": "user", "content": user}],
            model=model, timeout=timeout, max_tokens=4000)
        full_analysis = _sanitize_e4_step2(r["content"])
        analyses: Dict[str, str] = {d: "" for d in _eval_rules.E4_DIMS}
        analyses["_cross"] = _e4_step2_tail(full_analysis)

        stats = [{"dim": "ALL", "tokens": r["tokens"], "time_ms": r["time_ms"], "model": model}]
        return jsonify({"ok": True, "analyses": analyses,
                        "stats": stats, "failed": [], "model": model,
                        "full_analysis": full_analysis})
    except Exception as exc:
        return jsonify({"ok": False, "analyses": {}, "stats": [], "failed": ["ALL"],
                        "model": model, "error": str(exc)})


@bp.route("/api/prompt-lab/e4/step3", methods=["POST"])
@role_required('admin')
def prompt_lab_e4_step3():
    """E4 工作流 Step3：综合成文。

    AI 只写「总览」段；最终协议由 Python 确定性拼装（AI 不碰数据行，保证 Y4 原名）。
    不落库，直接返回 content_md。
    """
    data = request.get_json(force=True)
    items = data.get("items", [])
    include_raw = bool(data.get("include_raw", False))
    analyses = data.get("analyses") or {}
    full_analysis = (data.get("full_analysis") or "").strip()
    interpretation = (data.get("interpretation") or "").strip()
    model = os.environ.get("E4_STEP3_MODEL", "qwen-plus")
    timeout = int(os.environ.get("E4_STEP_TIMEOUT", "180"))

    # 规则兜底名单判定（AI 只写理由，不得改判）
    list_placement = _determine_list_placement(items, mapping=None)

    # 1) AI 写总览（名单归属以 Python 规则为准）
    system = _e4_step3_system(list_placement.get("category")
                              or list_placement.get("placement") or "（未判定）")
    user = (f"【综合分析草稿】\n{full_analysis or analyses}\n\n"
            f"【Y4 原始 AI 解读（可选参考，非客观事实）】\n{interpretation or '（无）'}")
    try:
        r = _dashscope_chat(
            [{"role": "system", "content": system},
             {"role": "user", "content": user}],
            model=model, timeout=timeout, max_tokens=2500)
        overview_md = r["content"]
        stats = {"tokens": r["tokens"], "time_ms": r["time_ms"], "model": model}
    except Exception as exc:
        overview_md = f"（总览生成失败：{exc}）"
        stats = {"tokens": 0, "time_ms": 0, "model": model, "error": str(exc)}

    # 2) Python 确定性拼装最终协议
    student_name = _get_student_name_from_items(items)
    content_md = _assemble_e4_protocol(items, include_raw, analyses, overview_md, full_analysis, interpretation)
    return jsonify({"ok": True, "content_md": content_md, "stats": stats,
                    "student_name": student_name, "list_placement": list_placement})


@bp.route("/api/prompt-lab/y4-export/json", methods=["POST"])
@role_required('admin')
def prompt_lab_y4_export_json():
    """Generalized Y4 JSON 导出（非 E4）：涵盖全部数据点 + AI 解读。

    不含 code、不含 E4 框架分组；按 Y4 四维组织。
    """
    data = request.get_json(force=True)
    items = data.get("items", [])
    interpretation = (data.get("interpretation") or "").strip()

    report_path = DATA_DIR / "report_data.json"
    student: Dict[str, Any] = {}
    if report_path.exists():
        student = json.loads(report_path.read_text(encoding="utf-8")).get("student", {}) or {}
    student_name = student.get("name") or "测试"

    payload = _build_y4_payload(items, interpretation, student, student_name)
    return jsonify({"ok": True, "json": payload,
                    "filename": f"Y4数据_{student_name.replace(' ', '').replace('/', '_')}.json"})


@bp.get("/api/institute/calendar")
@role_required("L1", "L2", "admin")
def personal_calendar():
    import institute
    try:
        return jsonify(ok=True, **institute.calendar(current_user()["user_id"]))
    except PermissionError as exc:
        return _err(str(exc), 403)


@bp.put("/api/institute/calendar")
@role_required("L1", "L2", "admin")
@_csrf_required
def publish_calendar():
    import institute
    import app_utils
    try:
        uid = current_user()["user_id"]
        institute.publish(uid, request.get_json(silent=True))
        app_utils.invalidate_session_user(uid)
        return personal_calendar()
    except PermissionError as exc:
        return _err(str(exc), 403)
    except institute.CalendarConflict as exc:
        return _err(str(exc), 409)
    except ValueError as exc:
        return _err(str(exc))


@bp.get("/api/institute/activity")
@role_required("admin")
def institute_activity():
    import institute
    view = request.args.get("view", "bookings")
    page = request.args.get("page", 1, type=int)
    if view not in ("bookings", "referrals", "reports") or not 1 <= page <= 1000000:
        return _err("列表参数无效")
    data = institute.activity(view, request.args.get("q", "").strip()[:100], page,
                              office_ids=_db.list_user_office_ids(current_user()["user_id"]))
    if view != "reports":
        for row in data["rows"]:
            row["source"] = _source_label(row["source"])
    return jsonify(ok=True, **data)


@bp.get("/api/institute/team")
@role_required("admin")
def institute_team():
    import institute
    today = _booking_now().date()
    try:
        day = date.fromisoformat(request.args.get("date", ""))
    except ValueError:
        return _err("请选择日期")
    if not today < day <= today + timedelta(days=BOOKING_MAX_DAYS_AHEAD):
        return _err("请选择可预约周期内的日期")
    offices = _db.list_user_office_ids(current_user()["user_id"])
    response = jsonify(ok=True, **institute.team_day(day, offices, _booking_now()))
    response.headers["Cache-Control"] = "private, no-store"
    return response


@bp.get("/api/institute/team/<int:booking_id>")
@role_required("admin")
def team_candidates(booking_id):
    return _team_assignment(booking_id)


@bp.post("/api/institute/team/<int:booking_id>")
@role_required("admin")
@_csrf_required
def team_assignment(booking_id):
    return _team_assignment(booking_id)


def _team_assignment(booking_id):
    booking = _db.get_booking_detail(booking_id)
    if not booking or not _admin_office_allowed(booking["location_id"]):
        return _err("无权处理该预约", 403)
    if (booking["status"] not in ("pending", "confirmed") or booking["assessor_id"] is not None
            or datetime.fromisoformat(booking["appointment_time"]) < _booking_now()):
        return _err("预约已更新，请刷新待分配列表", 409)
    if request.method == "GET":
        candidates = _db.get_assessor_candidates(booking) if _db.team_scheduling() else []
        return jsonify(ok=True, candidates=[dict(id=c["id"], name=c["display_name"], level=c["level"]) for c in candidates])
    data = request.get_json(silent=True)
    if (not isinstance(data, dict) or type(data.get("assessor_id")) is not int
            or type(data.get("office_id")) is not int or not isinstance(data.get("when"), str)):
        return _err("请选择测评老师")
    try:
        _db.assign_booking_assessor(booking_id, data["assessor_id"], require_l1=True,
                                    office_ids=_db.list_user_office_ids(current_user()["user_id"]),
                                    expected=(data["office_id"], data["when"]))
    except ValueError as exc:
        return _err(str(exc), 409)
    return jsonify(ok=True)
