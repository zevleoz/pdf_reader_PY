"""Loopback-only Feishu stand-in. Start with python3 scripts/feishu_login_preview.py."""
import logging
import os
import secrets
from tempfile import TemporaryDirectory
from urllib.parse import urlencode

from maitian_demo import isolate

HOST, PORT = "127.0.0.1", 5187
ORIGIN = f"http://{HOST}:{PORT}"

PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>本机模拟授权 · 麦田</title>
<style>
body{background:#fdfcf8;margin:6vh auto;width:min(90%,540px);font:15px/1.55 system-ui;color:#181918}
h1{border-top:2px solid;padding-top:18px;font-size:27px}
p{color:#555}button,a{background:none;border:0;border-bottom:1px solid #ccc;cursor:pointer;
padding:14px 0;width:100%;font:inherit;text-align:left;color:inherit;display:block;text-decoration:none}
button:hover,a:hover,strong{color:#bd1224}
</style><strong>麦田 Family Institute · 本机模拟</strong>
<h1>{{"绑定已有账号" if linking else "使用飞书登录"}}</h1>
<p>以下均为虚构身份。只测试本机登录流程，不会连接飞书。</p>
<form method="post">
{% if linking %}
<button name="choice" value="owner">授权本人的工作飞书 · 绑定原 L3</button>
<button name="choice" value="second">绑定冲突 · 此飞书已绑定另一位 L2</button>
{% else %}
<button name="choice" value="new">新老师 · 首次开户</button>
{% if previous %}<button name="choice" value="again">上次的新老师 · 再次登录</button>{% endif %}
<button name="choice" value="owner">已有 L3 · {{ "再次登录" if bound else "尚未绑定" }}</button>
<button name="choice" value="second">已绑定 L2 · 直接登录</button>
{% endif %}
<button name="choice" value="outside">不在教师群</button>
<button name="choice" value="tenant">其他组织</button>
<button name="choice" value="offline">飞书服务不可用</button>
<button name="choice" value="cancel">取消授权</button>
</form><a href="/login">← 返回登录方式</a></html>"""


def build_preview():
    from flask import Flask, abort, g, request, render_template_string, redirect, session
    from werkzeug.wrappers import Response
    import db
    import feishu_login as sso
    from app import app

    os.environ.update(FEISHU_LOGIN_APP_ID="cli_preview", FEISHU_LOGIN_APP_SECRET=secrets.token_hex(),
                      FEISHU_LOGIN_TENANT_KEY="preview", FEISHU_LOGIN_CHAT_ID="oc_preview",
                      FEISHU_LOGIN_REDIRECT_URI="https://preview.invalid/auth/feishu/callback")
    provider = Flask(__name__, static_folder=None)
    provider.secret_key = app.secret_key
    for server in (app, provider):
        server.config.update(SESSION_COOKIE_NAME="mt_login_preview", TEMPLATES_AUTO_RELOAD=True)
    app.jinja_env.auto_reload = True
    password = secrets.token_urlsafe()
    owner = db.create_user("preview", password, "L3", display_name="示例管理员")
    second = db.create_user("second", secrets.token_urlsafe(), "L2", display_name="示例老师")
    with db.Session(db.engine) as sess:
        sess.get(db.User, second).feishu_login_subject = sso._subject(sso.config(), "ou_second")
        sess.commit()
    members = {"ou_owner", "ou_second"}

    @provider.route("/simulate", methods=["GET", "POST"])
    def simulate():
        flow = session.get("_feishu_flow")
        if not flow:
            return redirect("/login")
        if request.method == "GET":
            return render_template_string(PAGE, linking="link" in flow,
                                          previous=request.cookies.get("mt_last") in members,
                                          bound=db.get_user_by_id(owner)["feishu_login"])
        choice = request.form.get("choice")
        if choice == "new":
            oid = "ou_new_" + secrets.token_hex(8)
            members.add(oid)
        elif choice == "again" and request.cookies.get("mt_last", "").startswith("ou_new_"):
            oid = request.cookies["mt_last"]
        elif choice in ("owner", "second", "cancel", "tenant", "outside", "offline"):
            oid = "ou_" + choice
        else:
            abort(400)
        params = {"state": flow["state"]}
        if choice == "cancel":
            params["error"] = "access_denied"
        else:
            params["code"] = secrets.token_urlsafe()
            session["_simulation"] = [params["code"], oid, flow["verifier"]]
        response = redirect("/auth/feishu/callback?" + urlencode(params), code=303)
        if choice == "new":
            response.set_cookie("mt_last", oid, httponly=True, samesite="Strict")
        return response

    def post(path, data, *args, **kwargs):
        if path != "/open-apis/authen/v2/oauth/token":
            raise sso.api.FeishuError("offline")
        code, oid, verifier = session.pop("_simulation", (None, None, None))
        if data["code"] != code or data["code_verifier"] != verifier or oid == "ou_offline":
            raise sso.api.FeishuError("simulation")
        g.oid = oid
        return {"code": 0, "access_token": "local"}

    def get(path, token):
        if path == "authen/v1/user_info":
            return {"open_id": g.oid, "tenant_key": "other" if g.oid == "ou_tenant" else "preview",
                    "name": "示例管理员" if g.oid == "ou_owner" else "示例老师"}
        if path.startswith("im/v1/chats/oc_preview/members?"):
            return {"items": [{"member_id": oid} for oid in members.copy()], "has_more": False}
        raise sso.api.FeishuError("offline")

    sso.api._post = post
    sso._login_token = lambda cfg: "local"
    sso._get = get

    @app.after_request
    @provider.after_request
    def local_only(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self' data: blob: 'unsafe-inline'; connect-src 'self'; "
            "form-action 'self'; frame-ancestors 'none'")
        if request.path == "/auth/feishu" and response.location and response.location.startswith("https://accounts.feishu.cn/"):
            response.location = "/simulate"
        if request.path == "/login" and response.status_code == 200:
            helper = """<button type="button" class="action" id="demoFill"
                onclick="document.getElementById('user').value='preview';document.getElementById('pwd').value='%s'">
                本机模拟 · 填入示例 L3</button>""" % password
            response.set_data(response.get_data(as_text=True).replace("</form>", helper + "</form>"))
        return response

    def local(environ, start_response):
        # A no-referrer form submission may carry Origin: null.
        origin = environ.get("HTTP_ORIGIN")
        same_site = environ.get("HTTP_SEC_FETCH_SITE") == "same-origin"
        if (environ.get("REMOTE_ADDR") != HOST or environ.get("HTTP_HOST") != f"{HOST}:{PORT}"
                or (origin != ORIGIN and not same_site and (origin or environ["REQUEST_METHOD"] != "GET"))
                or any(k.startswith("HTTP_X_FORWARDED_") for k in environ)):
            return Response(status=403)(environ, start_response)
        path = environ["PATH_INFO"]
        if path == "/":
            return Response(status=302, headers={"Location": "/login"})(environ, start_response)
        if path not in {"/simulate", "/login", "/logout", "/platforms", "/api/app/boot", "/api/admin/login",
                        "/api/admin/logout", "/api/admin/check", "/m1/assets/login_crest_white.png", "/favicon.ico",
                        "/api/locations", "/student/login", "/booking", "/style.css"} and not path.startswith(
                ("/auth/feishu", "/app/", "/api/institute/", "/api/availability", "/branding/", "/static/")):
            return Response("仅供本机登录预览。请返回 /login", status=404,
                            content_type="text/plain; charset=utf-8")(environ, start_response)
        return (provider if path == "/simulate" else app)(environ, start_response)

    return local


if __name__ == "__main__":
    from werkzeug.serving import run_simple

    with TemporaryDirectory(prefix="mt-login-") as directory:
        isolate(directory)
        application = build_preview()
        logging.getLogger("werkzeug").disabled = True
        print(f"Open {ORIGIN}/login", flush=True)
        run_simple(HOST, PORT, application, threaded=True)
