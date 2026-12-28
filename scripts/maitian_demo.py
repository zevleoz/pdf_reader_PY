"""Run python scripts/maitian_demo.py, then open http://127.0.0.1:5186/demo.

Local disposable fixture only. Restart to reset. Use a private browser window
for a second simultaneous role. Never mount this launcher on a public server.
"""
from datetime import datetime, timedelta
import json
import os
from threading import Lock
from pathlib import Path
import secrets
import sys
from tempfile import TemporaryDirectory

HOST = "127.0.0.1"
PORT = 5186
ORIGIN = f"http://{HOST}:{PORT}"
REVIEW = Path(__file__).resolve().parents[4] / "output" / "maitian-l2-review.html"
NOTES = REVIEW.with_name("maitian-l2-36-feedback.json")


def isolate(directory):
    # Run before importing any application module, including the DB engine.
    path = os.defpath
    os.environ.clear()
    os.environ.update(PATH=path, HOME=directory, TMPDIR=directory,
                      DATABASE_URL=f"sqlite:///{directory}/demo.db",
                      SECRET_KEY=secrets.token_hex(32), PYTHON_DOTENV_DISABLED="1",
                      Y4_TABLET_PIN="123456（演示）")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    os.chdir(directory)
    from scripts.maitian_samples import configure_demo
    configure_demo(directory)
    import app_utils
    for attr, subdirectory in [("DATA_DIR","data"), ("INPUT_DIR","input"), ("OUTPUT_DIR","output"),
                               ("UPLOAD_DIR","data/uploads")]:
        path = Path(directory) / subdirectory
        path.mkdir(parents=True, exist_ok=True)
        setattr(app_utils, attr, path)
    app_utils.JOB_FILE = app_utils.DATA_DIR / "_job.json"
    app_utils.JOB_LOG_FILE = app_utils.DATA_DIR / "_job.log"

    def offline(event, args):
        if event in {"socket.connect", "socket.sendto", "socket.sendmsg",
                     "subprocess.Popen", "os.system", "os.posix_spawn"}:
            raise PermissionError("External integrations disabled in the local demo")

    sys.addaudithook(offline)


def seed():
    import db
    import institute

    today = db.booking_today()
    roles = {}

    def account(name, level, description):
        uid = db.create_user(f"demo{len(roles)}", secrets.token_urlsafe(), level,
                             display_name=name)
        roles[uid] = (level, name, description)
        return uid

    admin = account("排班管理员", "L3", "开通老师账号 · 分配预约 · 团队排班")
    for office, names, children in zip(db.list_locations(),
                                       [("林老师", "夏老师"), ("周老师",), ("刘老师",)],
                                       [("小雨", "小禾"), ("小溪", "安安"), ("可可", "果果")]):
        loc = office["id"]
        teachers = []
        for index, name in enumerate(names):
            uid = account(name, "L2" if index else "L1", office["name"] + (" · My availability" if index else " · L1 手册与 L2 成长之路"))
            teachers.append(uid)
            slots = [f"{today + timedelta(days=i)}|{slot}"
                     for i in range(1, 15) if (i + index) % 7 not in (0, 6)
                     for slot in db.TIME_SLOTS
                     if ("13:00" <= slot if index else slot < "16:30")]
            institute.publish(uid, dict(today=str(today), days=14, office_id=loc,
                                        revision=0, availability=slots))

        for i, child in enumerate(children):
            day = today + timedelta(days=i + 1)
            sid = db.add_student(child)
            db.add_report(sid, day, "demo", "{}")
            bid = db.add_booking(child, datetime.fromisoformat(f"{day}T{14 if i else 9:02}:00"),
                                 student_id=sid, location_id=loc,
                                 source="referral" if i else "parent",
                                 requester_name="徐老师" if i else "")
            if not i:
                db.assign_booking_assessor(bid, teachers[0])
    sh = db.list_locations()[0]["id"]
    times = [f"{today + timedelta(days=i)}|{t}" for i in range(1, 8)
             for t in ("13:00","13:30","14:00","14:30","15:00","15:30")]
    institute.publish(admin, dict(today=str(today), days=14, office_id=sh,
                                  revision=0, availability=times))
    account("新老师", "L1", "首次入门 · 阅读手册与全部现场问答")
    return roles


PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>麦田 Family Institute · 员工体验</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#fcfaf5;color:#292622;
font:15px/1.55 -apple-system,"PingFang SC",system-ui,sans-serif}
main{width:min(700px,90%);margin:5vh auto;padding-bottom:28px}
header,button,a{display:flex;align-items:center;gap:12px}header{justify-content:space-between}
h1{font-size:clamp(26px,5vw,36px);line-height:1.3;letter-spacing:-.04em;margin:30px 0 6px}
p,small{color:#6b655c}form{margin:26px 0 12px;border-top:1px solid #dcd6ca}
button,a{font:inherit;color:inherit;background:none;cursor:pointer;border:0;
border-bottom:1px solid #dfdbd2;padding:14px 4px;width:100%;text-decoration:none;text-align:left}
button:hover,a:hover{background:#f5f1e8}span{flex:1}small{display:block;font-size:13px}
b{color:#ac2734;font-size:13px;min-width:54px}strong{font-size:16px}
header strong{font-size:18px}header small{color:#2b6252}
button:focus-visible,a:focus-visible{outline:2px solid #226153}
</style><main>
<header><strong>麦田 Family Institute</strong><small>本机试用</small></header>
<h1>麦田员工工作区</h1>
<p>选 L1 体验手册、成长路径与测验。选 L3 查看团队排班或口试阅卷。</p>
{% if review %}<a href="/demo/review"><b>审题</b><span><strong>L2 分级简答题 · 36 题</strong><small>逐题写反馈，保存在本机，重启后保留</small></span>→</a>{% endif %}
<form method="post">
<button name="id" value="0"><b>家长</b><span><strong>提交预约</strong><small>已填入虚构信息，只需选择办公室和时间</small></span>→</button>
{% for id, (level, name, description) in roles.items() %}
<button name="id" value="{{ id }}"><b>{{ level }}</b>
<span><strong>{{ name }}</strong><small>{{ description }}</small></span>→</button>
{% endfor %}
<button name="id" value="-1"><b>登录</b><span><strong>使用新账号登录</strong><small>用 L3 刚创建的试用账号和初始密码进入</small></span>→</button>
</form>
<small>请仅使用示例数据。切换身份会影响同一浏览器的其他标签页，重启试用服务会重置数据。</small>
</main></html>"""


def build_demo():
    from flask import Flask, abort, redirect, render_template_string, request, session
    from werkzeug.wrappers import Response
    from app import app
    from blueprints.auth import start_staff_session
    import db

    # Keep demo routes separate so the real app's L1 guard remains intact.
    demo = Flask(__name__, static_folder=None)
    demo.secret_key = app.secret_key
    for server in (app, demo):
        server.config["SESSION_COOKIE_NAME"] = "maitian_local_demo"
    roles = seed()
    # The local reviewer needs the entire course, independent of staff onboarding.
    from staff_learning import LearningAccess
    with db.Session(db.engine) as s:
        for uid, (level, name, _) in roles.items():
            if level == "L1" and name != "新老师":
                s.add(LearningAccess(uid=uid, enrolled=datetime.utcnow(), quiz=datetime.utcnow()))
        s.commit()

    # The local reviewer and their notes are intentionally outside the app and demo DB.
    if REVIEW.is_file():
        notes_lock = Lock()

        @demo.get("/demo/review")
        def review():
            return Response(REVIEW.read_bytes(), mimetype="text/html", headers={"Cache-Control":"no-store"})

        @demo.route("/demo/review/notes", methods=["GET", "PUT"])
        def review_notes():
            if request.method == "PUT":
                if request.headers.get("Origin") != ORIGIN:
                    abort(403)
                if not request.content_length or request.content_length > 256_000:
                    abort(413)
                data = request.get_json()
                if (not isinstance(data, dict) or data.get("num") not in [f"{i:02d}" for i in range(1,37)]
                        or not isinstance(data.get("value"), str)):
                    abort(400)
            with notes_lock:
                notes = json.loads(NOTES.read_text()) if NOTES.exists() else {}
                if request.method == "PUT":
                    if data["value"].strip():
                        notes[data["num"]] = data["value"]
                    else:
                        notes.pop(data["num"], None)
                    tmp = NOTES.with_suffix(".tmp")
                    tmp.write_text(json.dumps(notes, ensure_ascii=False, indent=2, sort_keys=True))
                    tmp.replace(NOTES)
                    return "", 204
                return notes, 200, {"Cache-Control":"no-store"}

    @demo.route("/demo", methods=["GET", "POST"])
    def choose():
        if request.method == "GET":
            return render_template_string(PAGE, roles=roles, review=REVIEW.is_file())
        uid = request.form.get("id", type=int)
        if uid == -1:
            session.clear()
            return redirect("/login")
        if uid == 0:
            session.clear()
            return redirect("/booking?family=1")
        if uid not in roles:
            abort(400)
        start_staff_session(db.get_user_by_id(uid))
        return redirect({"L1": "/app/handbook", "L2": "/app/calendar"}.get(roles[uid][0], "/app/institute"))

    @demo.after_request
    @app.after_request
    def switch_link(response):
        response.headers["Content-Security-Policy"] = (
            "default-src 'self' data: blob: 'unsafe-inline'; connect-src 'self'; "
            "form-action 'self'; frame-ancestors 'none'"
        )
        if request.path == "/booking" and request.args.get("family") == "1" and response.status_code == 200:
            html = response.get_data(as_text=True)
            values = {"fName":"体验学生", "fParentPhone":"13800000000", "fParentName":"体验家长", "fAdvisor":"示例顾问"}
            for field, value in values.items():
                prefix, marker, rest = html.partition('id="' + field + '"')
                if marker:
                    html = prefix + marker + rest.replace('value=""', 'value="' + value + '"', 1)
            response.set_data(html)
        if (request.path.startswith(("/app/", "/booking", "/login")) and response.mimetype == "text/html"
                and response.status_code == 200 and not response.direct_passthrough):
            link = """<a href="/demo" style="position:fixed;bottom:40%;right:0;
            z-index:9999;background:#25473f;color:white;font:12px system-ui;
            padding:7px 3px;writing-mode:vertical-rl;border-radius:5px 0 0 5px;
            text-decoration:none">切换身份</a>"""
            html = response.get_data(as_text=True)
            if request.path.startswith("/app/"):
                link = '<a href="/demo" style="display:block;text-align:center;padding:14px;color:#25473f">切换试用身份</a>'
            if REVIEW.is_file() and request.path.startswith("/app/"):
                html = html.replace("</head>", '<meta name="local-quiz-review" content="/demo/review"></head>')
            response.set_data(html.replace("</body>", link + "</body>"))
        return response

    def local(environ, start_response):
        if (environ.get("REMOTE_ADDR") != HOST or environ.get("HTTP_HOST") != f"{HOST}:{PORT}"
                or environ.get("HTTP_ORIGIN", ORIGIN) != ORIGIN):
            return Response(status=403)(environ, start_response)
        path = environ["PATH_INFO"]
        if path == "/":
            return Response(status=302, headers={"Location": "/demo"})(environ, start_response)
        if path not in ("/api/admin/check", "/api/admin/login", "/api/account/password", "/platforms") and not path.startswith(("/demo", "/app/", "/booking", "/api/institute/", "/api/app/boot",
                                "/api/booking", "/api/availability", "/api/locations", "/api/users",
                                "/api/admin/logout", "/api/students", "/static/", "/branding/",
                                "/m1/assets/login_crest_white.png", "/favicon.ico", "/login", "/logout")):
            return Response("此功能不在本机试用范围内。请返回 /demo", status=404,
                            content_type="text/plain; charset=utf-8")(environ, start_response)
        target = demo if path.startswith("/demo") else app
        return target(environ, start_response)

    return local


if __name__ == "__main__":
    from werkzeug.serving import run_simple

    with TemporaryDirectory(prefix="maitian-") as directory:
        isolate(directory)
        application = build_demo()
        print(f"Open {ORIGIN}/demo", flush=True)
        run_simple(HOST, PORT, application, threaded=True)
