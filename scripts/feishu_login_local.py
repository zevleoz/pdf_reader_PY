"""Real OAuth against an ephemeral, loopback-only staff site. Run as a separate process."""
import getpass
import logging
import os
from pathlib import Path
import secrets
import sys
import tempfile
import warnings
from dataclasses import replace

ROOT = Path(__file__).resolve().parents[1]
HOST, PORT = "127.0.0.1", 5188
ORIGIN = f"http://{HOST}:{PORT}"
CALLBACK = "/auth/feishu/callback"
STATUS = ROOT / ".env.feishu-login.status"
READ = {"/login", "/logout", "/auth/feishu", CALLBACK, "/auth/feishu/confirm",
        "/platforms", "/app/calendar", "/app/handbook", "/app/journey", "/app/institute",
        "/api/app/boot", "/api/institute/calendar", "/api/institute/activity",
        "/api/institute/training/y4", "/favicon.ico", "/m1/assets/login_crest_white.png",
        "/branding/logo_color.png", "/style.css"}
WRITE = {"/api/institute/learning", "/api/admin/logout", "/api/admin/login", "/auth/feishu", "/auth/feishu/confirm"}


def status(event):
    # Only local, fixed status codes. Never log requests, cookies, IDs or response bodies.
    with STATUS.open("a", encoding="ascii") as f:
        f.write(event + "\n")


def isolate(directory):
    if "db" in sys.modules or "app" in sys.modules:
        raise RuntimeError("Must run in a dedicated process")
    os.environ.clear()
    os.environ.update(PATH=os.defpath, HOME=directory, TMPDIR=directory,
                      PYTHON_DOTENV_DISABLED="1", DATABASE_URL="sqlite:///:memory:",
                      SECRET_KEY=secrets.token_urlsafe(48))
    sys.path.insert(0, str(ROOT))
    os.chdir(directory)
    from scripts.maitian_samples import configure_demo
    configure_demo(directory)
    for line in (ROOT / ".env.feishu-login.local").read_text().splitlines():
        key, _, value = line.partition("=")
        if key in {"FEISHU_APP_ID", "FEISHU_LOGIN_TENANT_KEY", "FEISHU_LOGIN_CHAT_ID"}:
            os.environ["FEISHU_LOGIN_APP_ID" if key == "FEISHU_APP_ID" else key] = value.strip()
    import app_utils
    for attr, folder in (("DATA_DIR", "data"), ("INPUT_DIR", "input"), ("OUTPUT_DIR", "output"),
                         ("UPLOAD_DIR", "data/uploads")):
        path = Path(directory) / folder
        path.mkdir(parents=True, exist_ok=True)
        setattr(app_utils, attr, path)
    app_utils.JOB_FILE = app_utils.DATA_DIR / "_job.json"
    app_utils.JOB_LOG_FILE = app_utils.DATA_DIR / "_job.log"


def local_config():
    import feishu_login as sso
    # Use the production config validation, then pin both OAuth steps to the
    # same loopback address in this process only. No configurable HTTP hosts.
    os.environ["FEISHU_LOGIN_REDIRECT_URI"] = "https://127.0.0.1:5188" + CALLBACK
    cfg = sso.config()
    if not cfg:
        raise SystemExit("请检查本机应用、群、企业配置。")
    return replace(cfg, redirect=ORIGIN + CALLBACK)


def build(cfg, password, *, signup=False):
    from flask import request, session
    from werkzeug.wrappers import Response
    from app import app
    import db
    import feishu_login as sso

    if db.engine.url.database != ":memory:" or cfg.redirect != ORIGIN + CALLBACK:
        raise RuntimeError("Unexpected local settings")
    sso.config = lambda: cfg
    real_identity = sso.identity

    def private_identity(*args):
        oid, _ = real_identity(*args)
        return oid, "联调老师"

    sso.identity = private_identity
    app.config.update(SESSION_COOKIE_NAME="mt_oauth_5188", MAX_CONTENT_LENGTH=8192)
    db.create_user("local", password, "L3", display_name="联调管理员")
    previous = set()

    @app.after_request
    def observe(response):
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self' 'unsafe-inline' data: blob:; connect-src 'self'; frame-ancestors 'none'")
        if request.path in (CALLBACK, "/auth/feishu/confirm") and response.status_code == 303:
            if response.location == "/auth/feishu/confirm":
                status("awaiting_confirmation")
            elif response.location in ("/platforms", "/app/calendar", "/app/handbook", "/app/journey") and session.get("_feishu_login"):
                uid = session["user_id"]
                level = "L3" if session["role"] == "admin" else "L1"
                status(("returning_" if uid in previous else "first_") + level)
                previous.add(uid)
            else:
                from blueprints.auth import LOGIN_MESSAGES
                reason = (response.location or "").split("feishu=")[-1]
                status(reason if reason in LOGIN_MESSAGES else "denied")
        if request.path == "/api/institute/training/y4" and response.status_code == 200 and session.get("_feishu_login"):
            status("training_loaded")
        if request.path in ("/api/institute/activity", "/api/institute/calendar") and response.status_code == 200 and session.get("_feishu_login"):
            status("institute_loaded" if request.path.endswith("activity") else "calendar_loaded")
        if request.path == "/login" and response.status_code == 200:
            html = response.get_data(as_text=True)
            instruction = ("新老师测试 · 选择「使用飞书登录」，只开通临时 L1" if signup else
                           "仅使用终端提供的临时员工账号")
            note = f'<p style="margin:8px 0;font-size:13px">本机联调 · 真实飞书授权 · {instruction}</p>'
            response.set_data(html.replace("</header>", "</header>" + note))
        return response

    def local(environ, start_response):
        path, method = environ["PATH_INFO"], environ["REQUEST_METHOD"]
        if (environ.get("REMOTE_ADDR") != HOST or environ.get("HTTP_HOST") != f"{HOST}:{PORT}"
                or any(k.startswith("HTTP_X_FORWARDED_") for k in environ)
                or (method in ("POST", "PUT") and environ.get("HTTP_ORIGIN") != ORIGIN
                    and environ.get("HTTP_SEC_FETCH_SITE") != "same-origin")):
            return Response(status=403)(environ, start_response)
        if not ((method == "GET" and (path in READ or path.startswith("/app/assets/")))
                or (method == "PUT" and path == "/api/institute/oral/progress")
                or (method == "POST" and path in WRITE)):
            return Response(status=404)(environ, start_response)
        return app(environ, start_response)

    return local


def run(signup):
    from werkzeug.serving import make_server, WSGIRequestHandler
    import feishu_login as sso

    class Quiet(WSGIRequestHandler):
        def log(self, *args, **kwargs):
            pass

    logging.disable(logging.CRITICAL)
    warnings.simplefilter("error", getpass.GetPassWarning)
    STATUS.write_text("", encoding="ascii")
    status("waiting")
    print("本机联调 · 仅向飞书验证真实身份及群资格，临时员工库在退出时销毁。")
    print("请先确认飞书后台已添加", ORIGIN + CALLBACK)
    os.environ["FEISHU_LOGIN_APP_SECRET"] = getpass.getpass("粘贴 App Secret 后按回车（隐藏输入）  ").strip()
    if not os.environ["FEISHU_LOGIN_APP_SECRET"]:
        return
    cfg = local_config()
    try:
        if not sso.fetch_members(cfg):
            raise sso.api.FeishuError("empty")
    except sso.API_ERRORS:
        status("group_check_failed")
        raise SystemExit("未能读取指定教师群，请核对凭证及群权限。")
    password = secrets.token_hex(5)
    # SQLite :memory: lives on one thread. Bind before accepting any request.
    with make_server(HOST, PORT, build(cfg, password, signup=signup), threaded=False, request_handler=Quiet) as server:
        status("ready")
        print("请在本机浏览器打开", ORIGIN + "/login")
        if signup:
            print("新老师测试 · 点「使用飞书登录」，再选「我没有员工账号，确认开通 L1」。")
        else:
            print("先选「绑定已有账号」。临时账号 local，临时密码", password)
        print("完成后退出，再点「使用飞书登录」。按 Ctrl+C 停止并清除本次数据。", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    signup = sys.argv[1:] == ["--signup"]
    if signup:
        STATUS = ROOT / ".env.feishu-signup.status"
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="mt-oauth-") as tmp:
        isolate(tmp)
        try:
            run(signup)
        except (KeyboardInterrupt, EOFError, getpass.GetPassWarning):
            pass
        finally:
            os.environ.pop("FEISHU_LOGIN_APP_SECRET", None)
            status("stopped")
