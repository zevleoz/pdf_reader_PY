"""认证蓝图：登录页 / 登录 / 登出 / 会话检查 / 本人账号与改密。"""
from __future__ import annotations

import os
import re
import secrets
import time
from flask import make_response
from werkzeug.security import check_password_hash
from functools import wraps
from hmac import compare_digest, digest

from flask import (Blueprint, current_app, jsonify, redirect, render_template, request,
                   session)

import booking_signup
import db as _db
import app_utils
import feishu_notify
import feishu_login as sso

bp = Blueprint("auth", __name__)


@bp.route("/login")
def login_page():
    cfg = _login_config()
    if not cfg:
        return _private(make_response(render_template("login.html")))
    _cancel_enrollment(cfg)
    reason = request.args.get("feishu")
    mode = request.args.get("mode")
    if not reason and mode not in ("link", "password"):
        resumed = _resume_feishu()
        if resumed is not None:
            return resumed
    if reason in ("link", "credentials"):
        mode = "link"
    return _private(make_response(render_template(
        "feishu_login.html", mode=mode if mode in ("link", "password") else "login",
        feishu_error=LOGIN_MESSAGES.get(reason), next_path=request.args.get("next"))))


LOGIN_MESSAGES = {
    "signed_in": "当前浏览器已登录员工账号。请先绑定原账号，或退出后再切换身份。",
    "scope": "请联系管理员，确认你在飞书应用的可用范围内。",
    "account": "工作飞书账号不可用，请联系管理员核对在职和账号状态。",
    "setup": "暂时无法开通 L1，请联系管理员检查办公室是否已启用。",
    "invalid": "授权已失效，请重新使用飞书登录。",
    "cancelled": "飞书授权已取消，可重新登录。",
    "tenant": "请切换到研究院所在的飞书组织后重试。",
    "group": "请联系管理员加入指定教师群后重试。",
    "inactive": "员工账号已停用或没有研究院权限，请联系管理员核对账号状态和级别。",
    "conflict": "绑定信息已变化或存在冲突。请联系管理员核对员工账号与飞书绑定关系。",
    "link": "此飞书已接收员工通知，请先验证原账号，再绑定登录。",
    "credentials": "账号或密码有误，或该账号不支持飞书登录。",
    "unavailable": "暂时无法验证飞书身份和群成员资格，请稍后重试或使用原账号登录。",
    "limited": "尝试次数过多，请稍后重试。",
}


def _login_config():
    if not current_app.testing and current_app.secret_key == "dev-key-change-in-production":
        return None
    return sso.config()


def _private(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
    return response


def _failed(reason, *, linking=False):
    query = ("mode=link&" if linking else "") + "feishu=" + reason
    return _private(redirect("/login?" + query, code=303))


def _cancel_enrollment(cfg):
    ticket = session.pop("_feishu_enrollment", None)
    if ticket:
        sso.discard(cfg, ticket)


def _matches(expected, field):
    return expected and compare_digest(expected.encode(), request.form.get(field, "").encode())


@bp.route("/auth/feishu", methods=["GET", "POST"])
def feishu_start():
    cfg = _login_config()
    if not cfg:
        return _failed("unavailable")
    _cancel_enrollment(cfg)
    if request.method == "GET":
        # Also handle a login button left open in an older tab.
        resumed = _resume_feishu()
        if resumed is not None:
            return resumed
    session.pop("_feishu_flow", None)
    flow = {"state": secrets.token_urlsafe(32), "verifier": secrets.token_urlsafe(48), "ts": time.time()}
    if request.method == "POST":
        # Linking requires both the original staff password and a fresh OAuth proof.
        if not _matches(session.get("_csrf_token"), "csrf"):
            return _failed("invalid", linking=True)
        if not app_utils.rate_fail_check(LOGIN_RATE_LIMIT, scope="login"):
            return _failed("limited", linking=True)
        user = _db.get_user_by_username(request.form.get("username", "").strip())
        if (not user or not user["is_active"] or user["role"] not in _db.TEAM_ROLES or user["feishu_only"]
                or not check_password_hash(user["password_hash"], request.form.get("password", ""))):
            app_utils.rate_fail_record(scope="login")
            return _failed("credentials")
        flow["link"] = {"uid": user["id"], "nonce": flow["state"],
                        "proof": sso.password_proof(user["password_hash"], flow["state"])}
    session["_feishu_flow"] = flow
    return _private(redirect(sso.authorize(cfg, flow["state"], flow["verifier"]), code=303))


@bp.get("/auth/feishu/callback")
def feishu_callback():
    flow = session.pop("_feishu_flow", None)
    cfg = _login_config()
    linking = bool(flow and flow.get("link"))
    if (not cfg or not flow or not 0 <= time.time() - flow["ts"] <= 300
            or not compare_digest(flow["state"].encode(), request.args.get("state", "").encode())):
        return _failed("invalid", linking=linking)
    error = request.args.get("error")
    if error:
        return _failed("cancelled" if error == "access_denied" else "unavailable", linking=linking)
    code = request.args.get("code")
    if not code:
        return _failed("invalid", linking=linking)
    try:
        result = sso.authenticate(cfg, code, flow)
    except sso.Denied as exc:
        return _failed(str(exc), linking=linking)
    if isinstance(result, sso.Pending):
        if session.get("role") in _db.TEAM_ROLES and app_utils.is_authenticated():
            sso.discard(cfg, result.ticket)
            return _failed("signed_in", linking=True)
        session["_feishu_enrollment"] = result.ticket
        return _private(redirect("/auth/feishu/confirm", code=303))
    return _finish_feishu(*result)


@bp.route("/auth/feishu/confirm", methods=["GET", "POST"])
def feishu_confirm():
    cfg = _login_config()
    ticket = session.get("_feishu_enrollment")
    if not cfg or not ticket:
        return _failed("invalid")
    try:
        if request.method != "POST":
            _, name = sso.enrollment(cfg, ticket)
            return _private(make_response(render_template(
                "feishu_login.html", mode="confirm", ticket=ticket, name=name)))
        if not _matches(session.get("_csrf_token"), "csrf") or not _matches(ticket, "ticket"):
            return _failed("invalid")
        session.pop("_feishu_enrollment")
        return _finish_feishu(*sso.confirm(cfg, ticket))
    except sso.Denied as exc:
        return _failed(str(exc))


def _finish_feishu(user, subject):
    app_utils.invalidate_session_user(user["id"])
    start_staff_session(user)
    session["_feishu_login"] = subject
    return _feishu_destination()


def _resume_feishu():
    # The before_request guard has already rechecked group eligibility.
    # Reuse only a signed staff session still bound to the same active account.
    subject = session.get("_feishu_login")
    if not subject:
        return None
    uid = session.get("user_id")
    if not uid or not sso.active_binding(uid, subject):
        session.clear()
        return None
    app_utils.invalidate_session_user(uid)
    if not app_utils.is_authenticated() or session.get("role") not in _db.TEAM_ROLES:
        session.clear()
        return None
    return _feishu_destination()


def _feishu_destination():
    from staff_learning import landing
    return _private(redirect(landing() if session["role"] in ("L1", "L2") else "/platforms", code=303))


def _platform_cards() -> list:
    """选择平台的卡片：Profiling 恒有，M1 按账号权限，E4 按环境变量。

    ``entry`` 说明点进去会到哪个页面（工作台 / 学生档案 / 前台交接），
    避免只看到产品名再读一段能力清单猜落点。
    """
    from blueprints.m1 import M1_PARTS

    role = session.get("role")
    if role in ("L1", "L2"):
        from staff_learning import landing
        return [{"key": "profiling", "title": "麦田 Family Institute", "desc": "个人工作区",
                 "entry": "进入工作区", "href": landing(), "blank": False}]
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
    if user.get("feishu_only"):
        session["feishu_only"] = True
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
        **({"feishu_only": True} if user.get("feishu_only") else {}),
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
