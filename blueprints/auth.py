"""认证蓝图：登录页 / 登录 / 登出 / 会话检查 / 本人账号与改密。"""
from __future__ import annotations

import os
import re
import secrets
from functools import wraps
from hmac import compare_digest, digest

from flask import (Blueprint, current_app, jsonify, redirect, render_template, request,
                   session)

import booking_signup
import db as _db
import app_utils
import feishu_notify

bp = Blueprint("auth", __name__)


@bp.route("/login")
def login_page():
    return render_template("login.html")


def _platform_cards() -> list:
    """选择平台的卡片：Profiling 恒有，M1 按账号权限，E4 按环境变量。

    ``entry`` 说明点进去会到哪个页面（工作台 / 学生档案 / 前台交接），
    避免只看到产品名再读一段能力清单猜落点。
    """
    from blueprints.m1 import M1_PARTS

    role = session.get("role")
    if role in ("L1", "L2"):
        return [{"key": "profiling", "title": "麦田 Family Institute", "desc": "My availability",
                 "entry": "查看日历", "href": "/app/calendar", "blank": False}]
    if role == "booking":
        return [{"key": "booking", "title": "员工预约", "desc": "新建和管理本人预约",
                 "entry": "进入预约", "href": "/booking?mine=1", "blank": False}]
    if role == "front":
        href, desc, entry = "/app/handoff", "今日预约与交接", "进入前台交接"
    elif role == "admin":
        href, desc, entry = "/app/institute", "预约、团队排班与报告", "进入研究院"
    elif role == "viewer":
        href, desc, entry = "/app/students", "学生档案与预约记录", "进入学生档案"
    else:
        href, desc, entry = "/app/workbench", "工作台、预约与学生档案", "进入研究院工作台"
    cards = [{
        "key": "profiling",
        "title": "麦田 Family Institute",
        "desc": desc,
        "entry": entry,
        "href": href,
        "blank": False,
    }]
    if session.get("role") == "front":
        return cards
    if app_utils.can_use_m1():
        labels = "、".join(part["label"] for part in M1_PARTS if part["enabled"])
        cards.append({
            "key": "m1",
            "title": "心有灵析",
            "desc": f"First Meeting：{labels}",
            "entry": "进入心有灵析",
            "href": "/m1",
            "blank": False,
        })
    e4_url = os.environ.get("E4_URL", "").strip()
    if e4_url:
        cards.append({
            "key": "e4",
            "title": "E4",
            "desc": "独立平台，有自己的账号和数据库",
            "entry": "在新标签打开",
            "href": e4_url,
            "blank": True,
        })
    return cards


@bp.route("/platforms")
@app_utils.page_login_required
def platforms_page():
    cards = _platform_cards()
    if len(cards) == 1:
        return redirect(cards[0]["href"])
    return render_template("platforms.html", cards=cards)


LOGIN_RATE_LIMIT = int(os.environ.get('Y4_LOGIN_RATE_LIMIT', '5'))


@bp.route("/api/admin/login", methods=["POST"])
def api_admin_login():
    # 登录限流：同一 IP 每分钟 5 次失败，超限 429（成功登录不计入并清空失败窗口）
    if not app_utils.rate_fail_check(LOGIN_RATE_LIMIT, scope='login'):
        return jsonify({"ok": False, "error": "尝试过多，请稍后再试"}), 429
    data = request.get_json(force=True, silent=True) or {}
    username = (data.get("username") or "").strip()
    password = data.get("password") or ""
    # 旧密码格式（只提交密码、无账号）：明确提示升级，且一律不放行
    if not username:
        app_utils.rate_fail_record(scope='login')
        return jsonify({"ok": False, "error": "系统已升级，请使用账号密码登录"}), 400
    user = _db.verify_user(username, password)
    if not user:
        identifier = booking_signup.normalize_identifier(username)
        if identifier and identifier != username:
            booking_user = _db.verify_user(identifier, password)
            if booking_user and booking_user["role"] == "booking":
                user = booking_user
    if not user:
        app_utils.rate_fail_record(scope='login')
        return jsonify({"ok": False, "error": "用户名或密码错误"}), 401
    app_utils.rate_fail_clear(scope='login')
    start_staff_session(user)
    return jsonify({"ok": True, "role": user['role'],
                    "display_name": session['display_name']})


def start_staff_session(user):
    session.clear()
    session['user_id'] = user['id']
    session['role'] = user['role']
    session['institute_level'] = user.get('institute_level')
    session['advisor_name'] = user.get('advisor_name') or ''
    session['display_name'] = user.get('display_name') or user['username']
    session['student_scope'] = user['student_scope']
    session['detail_level'] = user['detail_level']
    session['m1_access'] = user['m1_access']
    session['m1_admin'] = user.get('m1_admin') or 0
    session.permanent = True


@bp.route("/api/admin/logout", methods=["POST"])
def api_admin_logout():
    session.clear()
    return jsonify({"ok": True})


@bp.route("/logout")
def logout():
    """GET /logout：清 session 后回登录页（用户直接敲 URL 的场景）。"""
    session.clear()
    return redirect("/login")


def _csrf_required(view):
    """校验与登录/Cookie 同源的 CSRF token（前端 api.ts 统一带 X-CSRF-Token）。"""
    @wraps(view)
    def checked(*args, **kwargs):
        expected = session.get("_csrf_token") or ""
        supplied = request.headers.get("X-CSRF-Token", "")
        if not expected or not compare_digest(expected.encode("utf-8"),
                                               supplied.encode("utf-8")):
            return jsonify({"ok": False, "error": "请求校验失败，请刷新页面后重试"}), 403
        return view(*args, **kwargs)
    return checked


def _is_internal_staff() -> bool:
    """个人设置只给内部老师与管理员；前台只处理预约交接。"""
    return session.get("role") in ("admin", "advisor", "viewer", "L1", "L2")


@bp.route("/api/account")
@app_utils.login_required
def api_account_profile():
    """当前登录账号（供个人设置页显示只读登录名）。"""
    if not _is_internal_staff():
        return jsonify({"ok": False, "error": "无权访问"}), 403
    user = _db.get_user_by_id(session["user_id"])
    if not user:
        return jsonify({"ok": False, "error": "用户不存在"}), 404
    return jsonify({
        "ok": True,
        "username": user["username"],
        "display_name": user.get("display_name") or user["username"],
        "role": user["role"],
        "role_label": app_utils.role_label(user["role"]),
        "feishu_bound": bool(user.get("feishu_open_id")),
    })


def _feishu_code_digest(user_id: int, challenge_id: str, code: str) -> str:
    key = current_app.secret_key
    if isinstance(key, str):
        key = key.encode("utf-8")
    message = f"feishu-binding:{user_id}:{challenge_id}:{code}".encode("ascii")
    return digest(key, message, "sha256").hex()


@bp.route("/api/account/feishu/code", methods=["POST"])
@app_utils.role_required("admin", "advisor")
@_csrf_required
def api_account_feishu_code():
    data = request.get_json(silent=True)
    mobile = data.get("mobile") if isinstance(data, dict) and set(data) == {"mobile"} else None
    if not isinstance(mobile, str) or len(mobile) > 32:
        return jsonify({"ok": False, "error": "请输入绑定飞书的手机号"}), 400
    mobile = re.sub(r"[\s-]", "", mobile)
    if re.fullmatch(r"\+861[0-9]{10}", mobile):
        mobile = mobile[3:]
    if not re.fullmatch(r"(?:1[0-9]{10}|\+[1-9][0-9]{7,14})", mobile):
        return jsonify({"ok": False, "error": "请输入有效的手机号，境外号码请加区号"}), 400
    if not feishu_notify.is_configured():
        return jsonify({"ok": False, "error": "飞书通知暂未开通，请联系管理员"}), 503

    user_id = session["user_id"]
    challenge_id = secrets.token_hex(16)
    code = f"{secrets.randbelow(1_000_000):06d}"
    if not _db.reserve_feishu_binding(user_id, challenge_id, _feishu_code_digest(user_id, challenge_id, code)):
        return jsonify({"ok": False, "error": "请等 60 秒后再获取验证码"}), 429

    try:
        open_id = feishu_notify.resolve_open_id_by_mobile(mobile)
        if open_id:
            feishu_notify.send_text(
                open_id,
                f"预约网站的飞书绑定验证码为 {code}，10 分钟内有效。"
                "请只在预约网站输入验证码。如果这不是你发起的请求，请忽略。",
            )
            _db.mark_feishu_binding_sent(user_id, challenge_id, open_id)
    except (feishu_notify.FeishuError, TimeoutError):
        current_app.logger.warning("Failed to deliver a Feishu binding code")

    # Keep directory lookup results out of the browser response.
    return jsonify({"ok": True, "challenge_id": challenge_id})


@bp.route("/api/account/feishu/verify", methods=["POST"])
@app_utils.role_required("admin", "advisor")
@_csrf_required
def api_account_feishu_verify():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or set(data) != {"challenge_id", "code"}:
        return jsonify({"ok": False, "error": "请先获取验证码，再输入 6 位数字"}), 400
    challenge_id, code = data["challenge_id"], data["code"]
    if (not isinstance(challenge_id, str) or not re.fullmatch(r"[0-9a-f]{32}", challenge_id)
            or not isinstance(code, str) or not re.fullmatch(r"[0-9]{6}", code)):
        return jsonify({"ok": False, "error": "请先获取验证码，再输入 6 位数字"}), 400
    user_id = session["user_id"]
    if not _db.confirm_feishu_binding(user_id, challenge_id, _feishu_code_digest(user_id, challenge_id, code)):
        return jsonify({"ok": False, "error": "验证码无效、已过期或尝试次数已用完，请核对或重新获取"}), 400
    return jsonify({"ok": True})


@bp.route("/api/account/password", methods=["POST"])
@app_utils.login_required
@_csrf_required
def api_account_password():
    """本人修改登录密码：用户取自会话，校验当前密码后一次性更新哈希。"""
    if not _is_internal_staff():
        return jsonify({"ok": False, "error": "无权访问"}), 403
    data = request.get_json(force=True, silent=True)
    if not isinstance(data, dict):
        return jsonify({"ok": False, "error": "请求格式不正确"}), 400
    allowed = {"current_password", "new_password", "confirm_password"}
    if set(data) - allowed:
        return jsonify({"ok": False, "error": "只能修改本人登录密码"}), 400
    current = data.get("current_password") or ""
    new = data.get("new_password") or ""
    confirm = data.get("confirm_password") or ""
    if any(not isinstance(value, str) or not value for value in (current, new, confirm)):
        return jsonify({"ok": False, "error": "请填写当前密码、新密码和确认新密码"}), 400
    if new != confirm:
        return jsonify({"ok": False, "error": "两次输入的新密码不一致"}), 400
    user_id = session["user_id"]
    if not _db.change_own_password(user_id, current, new):
        return jsonify({"ok": False, "error": "当前密码不正确"}), 400
    app_utils.invalidate_session_user(user_id)
    return jsonify({
        "ok": True,
        "message": "密码已修改。当前登录状态保持有效，下次登录请使用新密码。",
    })


@bp.route("/api/admin/check")
def api_admin_check():
    u = app_utils.current_user()
    return jsonify({"ok": True, "authenticated": app_utils.is_authenticated(),
                    "user_id": u['user_id'], "role": u['role'],
                    "display_name": u['display_name'],
                    "advisor_name": u['advisor_name']})
