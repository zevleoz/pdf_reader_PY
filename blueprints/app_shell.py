"""新前端（Stage 3）：/app/* 返回构建好的单页，/app/assets/* 返回静态资源，
/api/app/boot 返回当前账号、可见范围、导航和平台卡片。"""
from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlencode

from flask import session, Blueprint, jsonify, make_response, redirect, request, send_from_directory
from markupsafe import escape

import app_utils
import staff_learning
from blueprints.auth import _csrf_required

bp = Blueprint("app_shell", __name__)

APP_DIR = Path(__file__).resolve().parent.parent / "static" / "app"
BOOT_MARK = "<!--app-boot-->"


@bp.route("/app/assets/<path:filename>")
def app_assets(filename):
    """构建产物（JS/CSS/字体）。文件名带内容哈希，可以长期缓存；不含学生数据，不需登录。"""
    return send_from_directory(str(APP_DIR / "assets"), filename, max_age=31536000)


@bp.route("/app/booking/new", strict_slashes=False)
def staff_booking_page():
    params = {key: request.args[key] for key in ("from", "student", "loc", "date", "time")
              if key in request.args}
    return redirect("/booking" + ("?" + urlencode(params) if params else ""))


@bp.route("/app/", defaults={"rest": ""})
@bp.route("/app/<path:rest>")
@app_utils.page_login_required
def app_page(rest):
    return render_app_page()


def render_app_page():
    index = APP_DIR / "index.html"
    if not index.is_file():
        return "前端尚未构建：请在 frontend/ 运行 npm run build", 503
    html = index.read_text(encoding="utf-8")
    meta = '<meta name="csrf-token" content="%s">' % escape(app_utils.get_csrf_token())
    html = html.replace(BOOT_MARK, meta, 1)
    resp = make_response(html)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.get("/api/institute/training/y4")
@app_utils.role_required("L1", "L2", "admin")
def y4_training():
    """Private keys, other questions and recordings must never enter learner responses."""
    response = jsonify(staff_learning.training())
    response.headers["Cache-Control"] = "private, no-store"
    return response


@bp.post("/api/institute/training/y4/tablet-pin")
@app_utils.role_required("L1")
@_csrf_required
def tablet_pin():
    if not staff_learning.access()["handbook"]:
        return jsonify(error="请先读完并确认 L1 手册"), 403
    pin = os.environ.get("Y4_TABLET_PIN", "").strip()
    if not pin:
        return jsonify(error="暂未设置平板密码，请联系管理员。"), 503
    response = jsonify(pin=pin)
    response.headers["Cache-Control"] = "private, no-store"
    return response


@bp.post("/api/institute/learning")
@app_utils.role_required("L1")
@_csrf_required
def learning():
    return staff_learning.update()


@bp.route("/api/app/boot")
def api_app_boot():
    if not app_utils.is_authenticated():
        return jsonify({"ok": False, "error": "未登录"}), 401
    from blueprints.auth import _platform_cards

    user = app_utils.current_user()
    role = user["role"]
    return jsonify({
        "ok": True,
        "user": {
            "display_name": user["display_name"],
            "role": role,
            "role_label": app_utils.role_label(role),
            **({"feishu_only": True} if session.get("feishu_only") else {}),
            "is_assessor": int(user.get("is_assessor") or 0),
            "office_id": user.get("office_id"),
        },
        **({"learning": staff_learning.access()} if role == "L1" else {}),
        "policy": app_utils.account_policy(),
        "nav": app_utils.nav_for_role(role),
        "platforms": _platform_cards(),
    })
