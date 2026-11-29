"""Flash 11 · Y4 生成与报告文件：接口审计运行时覆盖。

覆盖 blueprints/reports.py 的 22 条路由（分片上传/作业/进度/结果/报告数据 API/
导出/鉴权取件）以及 09/10/12 共用的「报告选择」与「旧记录 PDF 下载」契约。

真实 Flask 入口（app.create_app）+ 独立临时 SQLite；上传/输入/输出/作业目录全部
指到 tmp_path；AI 与渲染调用一律打桩，不访问外网、不启动 Chrome、不写真实库。
"""
from __future__ import annotations

import io
import json
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

import app_utils
import db as _db
import y4_upload
from blueprints import reports as reports_api

PASSWORD = "pw-123456"
CSRF = "csrf-flash11"
BASE_DIR = Path(__file__).resolve().parent
HIDDEN_LABEL = "职业价值观-成就感"      # 095：/raw 必须过滤
ORDER_LABEL = "职业价值观排序1"          # 110：排序项保留


# ---------------------------------------------------------------------------
# 种子数据
# ---------------------------------------------------------------------------
def _schema():
    return [
        {"code": "001", "label": "身高", "type": "number", "value": "170",
         "unit": "cm", "source_pdf": "B2"},
        {"code": "002", "label": "体重", "type": "number", "value": "60",
         "unit": "kg", "source_pdf": "B2"},
        {"code": "063", "label": "学习动机-自我效能感", "type": "number",
         "value": "6.1", "source_pdf": "B3"},
        {"code": "068", "label": "学习方法与策略-学习深层方法与策略", "type": "number",
         "value": "5.5", "source_pdf": "B3"},
        {"code": "095", "label": HIDDEN_LABEL, "type": "number", "value": "4.2",
         "source_pdf": "B6"},
        {"code": "110", "label": ORDER_LABEL, "type": "string", "value": "成就感",
         "source_pdf": "B6"},
    ]


def _raw(name: str = "林一"):
    return {
        "student": {"name": name, "gender": "女", "birthday": "2010-05-01",
                    "grade": "10", "school": "某中学", "teacher": "Alice",
                    "test_date": "2026-11-01"},
        "pdf_titles": ["B2", "B3", "B6"],
        "schema_124": _schema(),
        "b3_detail": {"motivation_type": "目标驱动", "method_type": "深度加工",
                      "practice_dims": [], "practice_items": [],
                      "exec_dims": [], "exec_items": []},
        "edits": [],
    }


class FakeHTTPResponse:
    """模拟 urlopen 的上下文管理器。"""

    def __init__(self, payload: dict):
        self._body = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture()
def world(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'flash11.db'}")

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_connection, _record):
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    _db.Base.metadata.create_all(engine)
    monkeypatch.setattr(_db, "engine", engine)
    app_utils._SESSION_USER_CACHE.clear()
    app_utils._RATE_BUCKETS.clear()

    w = SimpleNamespace(root=tmp_path)
    w.input_dir = tmp_path / "input"
    w.output_dir = tmp_path / "output"
    w.data_dir = tmp_path / "data"
    w.upload_dir = tmp_path / "uploads"
    for d in (w.input_dir, w.output_dir, w.data_dir, w.upload_dir):
        d.mkdir()
    for name, path in (("INPUT_DIR", w.input_dir), ("OUTPUT_DIR", w.output_dir),
                       ("DATA_DIR", w.data_dir), ("UPLOAD_DIR", w.upload_dir)):
        monkeypatch.setattr(reports_api, name, path)
    monkeypatch.setattr(reports_api, "JOB_FILE", w.data_dir / "_job.json")
    monkeypatch.setattr(reports_api, "JOB_LOG_FILE", w.data_dir / "_job.log")
    monkeypatch.setattr(y4_upload, "DATA_DIR", w.data_dir)
    monkeypatch.setattr(y4_upload, "OUTPUT_DIR", w.output_dir)
    # 生成完成后的 6AM 钩子：单独在 Flash 12 覆盖，这里只记录调用
    w.six_am_calls = []
    monkeypatch.setattr(reports_api, "_run_six_am_hook",
                        lambda rid: w.six_am_calls.append(rid))
    import questionnaire_store
    monkeypatch.setattr(questionnaire_store, "recognize_for_report", lambda rid: {})

    w.admin_id = _db.create_user("f11-admin", PASSWORD, "admin",
                                 display_name="审计管理员")
    w.viewer_id = _db.create_user("f11-view", PASSWORD, "viewer",
                                  display_name="只读账号")
    w.alice_id = _db.create_user("f11-alice", PASSWORD, "advisor",
                                 advisor_name="Alice", display_name="江顾问")
    w.bob_id = _db.create_user("f11-bob", PASSWORD, "advisor",
                               advisor_name="Bob", display_name="罗顾问")
    office_id = _db.ensure_locations()
    w.front_id = _db.create_user("f11-front", PASSWORD, "front",
                                 display_name="前台", office_id=office_id)

    raw_new = _raw()
    raw_old = _raw()
    with Session(engine) as sess:
        mine = _db.Student(student_code="Y4-1101", name="林一", grade="10",
                           advisor_name="Alice", gender="女")
        other = _db.Student(student_code="Y4-9902", name="陈二", grade="11",
                            advisor_name="Bob")
        sess.add_all([mine, other])
        sess.commit()
        w.mine_id, w.other_id = mine.id, other.id

        # r_new：created_at 最新（旧接口的「最新」）；report_date 较旧
        r_new = _db.Report(student_id=mine.id, report_date=date(2026, 11, 1),
                           pdf_path="", data_json=json.dumps(raw_new, ensure_ascii=False),
                           interpretation="已存解读-new",
                           created_at=datetime(2026, 11, 25, 10, 0, 0))
        # r_old：report_date 最新（SPA 的「最新」）；created_at 较旧；无解读
        r_old = _db.Report(student_id=mine.id, report_date=date(2026, 12, 1),
                           pdf_path="", data_json=json.dumps(raw_old, ensure_ascii=False),
                           created_at=datetime(2026, 11, 20, 10, 0, 0))
        r_bob = _db.Report(student_id=other.id, report_date=date(2026, 10, 10),
                           pdf_path="", data_json=json.dumps(_raw("陈二"), ensure_ascii=False),
                           interpretation="陈二的解读",
                           created_at=datetime(2026, 11, 10, 10, 0, 0))
        sess.add_all([r_new, r_old, r_bob])
        sess.commit()
        w.r_new, w.r_old, w.r_bob = r_new.id, r_old.id, r_bob.id

        w.minutes_id = None
        minutes = _db.MeetingMinutes(student_id=mine.id, report_id=r_new.id,
                                     transcript_text="逐字稿", minutes_text="纪要正文")
        six = _db.SixAmProfile(student_id=mine.id, report_id=r_new.id,
                               profile_json="{}", version=1)
        sess.add_all([minutes, six])
        sess.commit()
        w.minutes_id = minutes.id
        w.six_id = six.id

    # 旧批量流程留下的成品文件（pdf_path 指向它）
    w.legacy_pdf = w.output_dir / "凭远Y4评测报告_林一.pdf"
    w.legacy_pdf.write_bytes(b"%PDF-1.4 legacy")
    with Session(engine) as sess:
        sess.get(_db.Report, w.r_new).pdf_path = str(w.legacy_pdf)
        sess.commit()

    yield w
    app_utils._SESSION_USER_CACHE.clear()
    app_utils._RATE_BUCKETS.clear()
    engine.dispose()


@pytest.fixture()
def app(world):
    import app as app_module
    application = app_module.create_app()
    application.config["TESTING"] = True
    application.secret_key = "test-flash11"
    return application


def _client(app, **values):
    client = app.test_client()
    with client.session_transaction() as sess:
        sess.update(values)
        sess["_csrf_token"] = CSRF
    return client


@pytest.fixture()
def clients(app, world):
    return {
        "admin": _client(app, user_id=world.admin_id, role="admin"),
        "viewer": _client(app, user_id=world.viewer_id, role="viewer"),
        "alice": _client(app, user_id=world.alice_id, role="advisor",
                         advisor_name="Alice"),
        "bob": _client(app, user_id=world.bob_id, role="advisor",
                       advisor_name="Bob"),
        "front": _client(app, user_id=world.front_id, role="front"),
        "anon": app.test_client(),
    }


def _call(client, method, url, **kwargs):
    kwargs.setdefault("headers", {})["X-CSRF-Token"] = CSRF
    return getattr(client, method.lower())(url, **kwargs)


def _upload_chunk(client, key, index, total, data, upload_id):
    form = {"key": key, "upload_id": upload_id,
            "chunk": (io.BytesIO(data), f"{key}.part")}
    if total is not None:
        form["chunk_index"] = str(index)
        form["total_chunks"] = str(total)
    else:
        form["chunk_index"] = str(index)
    return client.post("/api/upload/chunk", data=form,
                       headers={"X-CSRF-Token": CSRF})


def _upload_all(client, upload_id, chunks, key="A2"):
    for index, chunk in enumerate(chunks):
        resp = _upload_chunk(client, key, index, len(chunks), chunk, upload_id)
        assert resp.status_code == 200, resp.get_data(as_text=True)


def _start(client, upload_id, manifest=None, **extra):
    form = {"upload_id": upload_id,
            "manifest": json.dumps(manifest or {}, ensure_ascii=False)}
    form.update(extra)
    return client.post("/api/generate/start", data=form,
                       headers={"X-CSRF-Token": CSRF})


@pytest.fixture()
def no_spawn(monkeypatch):
    """start 路由不真的拉起子进程/不睡眠。"""
    monkeypatch.setattr(reports_api.time, "sleep", lambda _s: None)
    calls = []

    class FakeProc:
        returncode = None

        def poll(self):
            return None

    def fake_popen(*args, **kwargs):
        calls.append((args, kwargs))
        return FakeProc()

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    return calls


# ===========================================================================
# 1. POST /api/upload/chunk
# ===========================================================================
def test_chunk_upload_role_matrix(clients, world):
    def form():
        return {"key": "A2", "upload_id": "u-role", "chunk_index": "0",
                "chunk": (io.BytesIO(b"%PDF-1.4 chunk"), "A2.part")}

    anon = clients["anon"].post("/api/upload/chunk", data=form())
    assert anon.status_code == 401
    assert anon.get_json()["error"] == "未登录"

    for who in ("viewer", "front"):
        resp = clients[who].post("/api/upload/chunk", data=form())
        assert resp.status_code == 403, who
    assert clients["viewer"].post("/api/upload/chunk", data=form()).get_json()["error"] == \
        "只读账号无权执行此操作"
    assert clients["front"].post("/api/upload/chunk", data=form()).get_json()["error"] == \
        "前台账号只能处理预约与账号交接"

    for who in ("admin", "alice"):
        resp = _upload_chunk(clients[who], "A2", 0, 1, b"%PDF-1.4 chunk",
                             "u-role-" + who)
        assert resp.status_code == 200, who
        assert resp.get_json() == {"ok": True, "received": 0}


def test_chunk_upload_validation(clients, world):
    admin = clients["admin"]
    cases = [
        ({"key": "Z9", "upload_id": "u", "chunk_index": "0",
          "chunk": (io.BytesIO(b"x"), "x.part")}, "上传参数不完整"),
        ({"key": "A2", "upload_id": "../evil", "chunk_index": "0",
          "chunk": (io.BytesIO(b"x"), "x.part")}, "upload_id 非法"),
        ({"key": "A2", "upload_id": "u", "chunk_index": "-1",
          "chunk": (io.BytesIO(b"x"), "x.part")}, "chunk_index 非法"),
        ({"key": "A2", "upload_id": "u", "chunk_index": "0", "total_chunks": "0",
          "chunk": (io.BytesIO(b"x"), "x.part")}, "total_chunks 非法"),
        ({"key": "A2", "upload_id": "u", "chunk_index": "3", "total_chunks": "3",
          "chunk": (io.BytesIO(b"x"), "x.part")}, "chunk_index 超出 total_chunks"),
        ({"key": "A2", "upload_id": "u-empty", "chunk_index": "0",
          "chunk": (io.BytesIO(b""), "x.part")}, "分片内容为空"),
    ]
    for form, error in cases:
        resp = admin.post("/api/upload/chunk", data=form,
                          headers={"X-CSRF-Token": CSRF})
        assert resp.status_code == 400, (form.get("key"), error)
        assert resp.get_json()["error"] == error

    # 同一 upload_id 的 total_chunks 前后不一致
    assert _upload_chunk(admin, "A2", 0, 3, b"zero", "u-total").status_code == 200
    resp = _upload_chunk(admin, "A2", 1, 4, b"one", "u-total")
    assert resp.status_code == 400
    assert "总数" in resp.get_json()["error"]


def test_chunk_replay_is_idempotent(clients, world):
    admin = clients["admin"]
    chunks = [b"zero" * 40, b"one" * 40]
    _upload_all(admin, "u-replay", chunks)
    # 模拟响应丢失后的重发：同一 index 覆盖同一文件
    assert _upload_chunk(admin, "A2", 1, 2, chunks[1], "u-replay").status_code == 200
    stored = (world.upload_dir / "u-replay" / "A2.000001.part").read_bytes()
    assert stored == chunks[1]


# ===========================================================================
# 2. POST /api/generate/start
# ===========================================================================
def test_start_assembles_input_and_cleans_chunks(clients, world, no_spawn):
    admin = clients["admin"]
    old = world.input_dir / "report_B3.pdf"
    old.write_bytes(b"old-input")
    _upload_all(admin, "u-good", [b"%PDF-1.4 a", b"-tail"])

    resp = _start(admin, "u-good", {"A2": {"filename": "a2.pdf"}})

    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert resp.get_json() == {"ok": True, "keys": ["A2"]}
    assert (world.input_dir / "report_A2.pdf").read_bytes() == b"%PDF-1.4 a-tail"
    assert not old.exists(), "start 成功后应清空上一份 input/"
    assert not (world.upload_dir / "u-good").exists()
    job = json.loads((world.data_dir / "_job.json").read_text(encoding="utf-8"))
    assert job["status"] == "running"
    assert job["percent"] == 1
    assert len(no_spawn) == 1


def test_start_missing_chunks_rejected_and_chunks_kept(clients, world, no_spawn):
    admin = clients["admin"]
    keep = world.input_dir / "report_A2.pdf"
    keep.write_bytes(b"previous-good-input")
    _upload_chunk(admin, "A2", 0, 3, b"zero", "u-missing")

    resp = _start(admin, "u-missing", {"A2": {"filename": "a2.pdf"}})

    assert resp.status_code == 400
    assert "A2" in resp.get_json()["error"]
    assert keep.read_bytes() == b"previous-good-input"
    # 分片目录保留（便于重试/排查）——F10-05 的清理建议跨到本单
    assert (world.upload_dir / "u-missing").exists()


def test_start_accepts_non_pdf_payload(clients, world, no_spawn):
    """分片装配层不校验 %PDF 魔数：与 /students/<code>/api/y4/read 不一致。"""
    admin = clients["admin"]
    _upload_all(admin, "u-junk", [b"NOT-A-PDF"])
    resp = _start(admin, "u-junk", {"A2": {"filename": "a2.pdf"}})
    assert resp.status_code == 200
    assert (world.input_dir / "report_A2.pdf").read_bytes() == b"NOT-A-PDF"


def test_start_running_job_409_before_touching_input(clients, world, no_spawn):
    admin = clients["admin"]
    (world.data_dir / "_job.json").write_text(json.dumps({
        "status": "running", "updated_at": time.time()}), encoding="utf-8")
    keep = world.input_dir / "report_A2.pdf"
    keep.write_bytes(b"previous")

    resp = _start(admin, "u-running", {})

    assert resp.status_code == 409
    assert resp.get_json()["error"] == "已有生成任务正在运行，请稍候"
    assert keep.read_bytes() == b"previous"


def test_start_unknown_upload_id_and_bad_roles(clients, world, no_spawn):
    assert _start(clients["admin"], "u-absent").get_json()["error"] == \
        "未找到上传数据，请重新上传"
    assert _start(clients["admin"], "u-absent").status_code == 400
    assert _start(clients["viewer"], "u-x").status_code == 403
    assert _start(clients["front"], "u-x").status_code == 403
    assert _start(clients["anon"], "u-x").status_code == 401


# ===========================================================================
# 3. GET /api/progress
# ===========================================================================
def _write_job(world, **fields):
    fields.setdefault("updated_at", time.time())
    (world.data_dir / "_job.json").write_text(
        json.dumps(fields, ensure_ascii=False), encoding="utf-8")


def test_progress_idle_shape(clients):
    resp = clients["admin"].get("/api/progress")
    assert resp.status_code == 200
    assert resp.get_json() == {"stage": "idle", "percent": 0, "message": "",
                               "status": "idle", "filename": "", "error": ""}


def test_progress_uses_newer_progress_file(clients, world):
    _write_job(world, status="running", percent=5, message="正在解析 PDF…",
               started_at=time.time() - 10)
    (world.data_dir / "_progress.json").write_text(json.dumps({
        "percent": 60, "message": "读取 B3", "stage": "extract"},
        ensure_ascii=False), encoding="utf-8")

    body = clients["admin"].get("/api/progress").get_json()

    assert (body["percent"], body["message"], body["stage"]) == (60, "读取 B3", "extract")
    assert body["status"] == "running"


def test_progress_ignores_progress_file_from_previous_job(clients, world):
    prog = world.data_dir / "_progress.json"
    prog.write_text(json.dumps({"percent": 90, "message": "上一轮"}),
                    encoding="utf-8")
    started = time.time()
    import os
    os.utime(prog, (started - 120, started - 120))
    _write_job(world, status="running", percent=5, message="正在解析 PDF…",
               started_at=started)

    body = clients["admin"].get("/api/progress").get_json()

    assert body["percent"] == 5
    assert body["message"] == "正在解析 PDF…"


def test_stale_running_job_is_not_printed_as_idle(clients, world):
    """20 分钟后 _job_running 放行新任务，但 /api/progress 始终显示 running。"""
    _write_job(world, status="running", percent=40, message="正在生成 PDF…",
               updated_at=time.time() - 1500)

    body = clients["admin"].get("/api/progress").get_json()

    assert body["status"] == "running"          # ← 卡死任务在进度接口里无法识别
    assert body["percent"] == 40
    assert reports_api._job_running() is False  # start 已可启动新任务
    assert clients["admin"].get("/api/progress").status_code == 200


def test_progress_roles(clients):
    assert clients["anon"].get("/api/progress").status_code == 401
    assert clients["viewer"].get("/api/progress").status_code == 200
    assert clients["front"].get("/api/progress").status_code == 403


# ===========================================================================
# 4. GET /api/generate/result
# ===========================================================================
def test_generate_result_no_job(clients):
    resp = clients["admin"].get("/api/generate/result")
    assert resp.status_code == 404
    assert resp.get_json()["error"] == "尚未生成报告"


def test_generate_result_pending_and_error(clients, world):
    _write_job(world, status="running", percent=30)
    resp = clients["admin"].get("/api/generate/result")
    assert resp.status_code == 409
    assert resp.get_json()["error"] == "报告尚未生成完成"

    _write_job(world, status="error", error="提取数据失败")
    resp = clients["admin"].get("/api/generate/result")
    assert resp.status_code == 409
    assert resp.get_json()["error"] == "提取数据失败"


def test_generate_result_serves_v2_by_default(clients, world):
    v1 = world.output_dir / "凭远Y4评测报告_林一.pdf"
    v2 = world.output_dir / "凭远Y4评测报告_v2_林一.pdf"
    v1.write_bytes(b"%PDF-1.4 v1")
    v2.write_bytes(b"%PDF-1.4 v2")
    _write_job(world, status="done", filename=v1.name, pdf_path=str(v1),
               filename_v2=v2.name, applied=7, total=12)

    resp = clients["admin"].get("/api/generate/result")

    assert resp.status_code == 200
    assert resp.get_data() == b"%PDF-1.4 v2"
    assert resp.mimetype == "application/pdf"
    assert resp.headers["X-Applied-Items"] == "7"
    assert resp.headers["X-Total-Items"] == "12"
    assert resp.headers["X-V2-Available"] == "1"
    assert resp.headers["Content-Disposition"].startswith("attachment;")
    assert "filename*=UTF-8''" in resp.headers["Content-Disposition"]

    legacy = clients["admin"].get("/api/generate/result?v=1")
    assert legacy.get_data() == b"%PDF-1.4 v1"
    assert "%E6%97%A7%E7%89%88" in legacy.headers["Content-Disposition"]  # 旧版

    head = clients["admin"].head("/api/generate/result")
    assert head.status_code == 200 and head.get_data() == b""


def test_generate_result_missing_v2_reports_legacy_available(clients, world):
    v1 = world.output_dir / "凭远Y4评测报告_林一.pdf"
    v1.write_bytes(b"%PDF-1.4 v1")
    _write_job(world, status="done", filename=v1.name, filename_v2="")

    resp = clients["admin"].get("/api/generate/result")

    assert resp.status_code == 404
    body = resp.get_json()
    assert body["legacy_available"] is True
    assert "新版报告生成失败" in body["error"]


def test_generate_result_roles(clients):
    assert clients["anon"].get("/api/generate/result").status_code == 401
    # viewer 读结果不被角色闸门挡下（未生成 → 404，而不是 403）
    assert clients["viewer"].get("/api/generate/result").status_code == 404
    assert clients["front"].get("/api/generate/result").status_code == 403


# ===========================================================================
# 5. POST /api/generate（旧同步入口）
# ===========================================================================
def _stub_pipeline(monkeypatch, world, *, extract_rc=0, write_pdf=True,
                   report_name="林一"):
    monkeypatch.setattr(reports_api.extract, "main", lambda: extract_rc)
    monkeypatch.setattr(reports_api.validate, "main", lambda: None)
    monkeypatch.setattr(reports_api, "apply_report_data",
                        lambda: {"applied": 7, "total_items": 12})

    def fake_generate():
        if write_pdf:
            (world.output_dir / f"凭远Y4评测报告_{report_name}.pdf").write_bytes(
                b"%PDF-1.4 generated")

    monkeypatch.setattr(reports_api._generate_module, "main", fake_generate)


def test_legacy_generate_requires_files_and_roles(clients, world, monkeypatch):
    _stub_pipeline(monkeypatch, world)

    def files():
        return {"A2": (io.BytesIO(b"%PDF-1.4 a2"), "a2.pdf")}

    resp = clients["admin"].post("/api/generate", data={},
                                 headers={"X-CSRF-Token": CSRF})
    assert resp.status_code == 400
    assert resp.get_json()["error"] == "请至少上传一份PDF文件"
    assert clients["viewer"].post("/api/generate", data=files(),
                                  headers={"X-CSRF-Token": CSRF}).status_code == 403
    assert clients["front"].post("/api/generate", data=files(),
                                 headers={"X-CSRF-Token": CSRF}).status_code == 403
    assert clients["anon"].post("/api/generate", data=files()).status_code == 401


def test_legacy_generate_archives_report_for_selected_student(clients, world,
                                                              monkeypatch):
    _stub_pipeline(monkeypatch, world)
    (world.data_dir / "report_data.json").write_text(json.dumps({
        "student": {"name": "林一", "gender": "女", "grade": "10",
                    "school": "某中学", "teacher": "Alice"},
        "schema_124": _schema(),
    }, ensure_ascii=False), encoding="utf-8")

    resp = clients["admin"].post(
        "/api/generate",
        data={"A2": (io.BytesIO(b"%PDF-1.4 a2"), "a2.pdf"),
              "student_id": str(world.mine_id)},
        headers={"X-CSRF-Token": CSRF})

    assert resp.status_code == 200, resp.get_data(as_text=True)[:300]
    assert resp.mimetype == "application/pdf"
    assert resp.get_data() == b"%PDF-1.4 generated"
    assert resp.headers["X-Applied-Items"] == "7"
    assert "filename*=UTF-8''" in resp.headers["Content-Disposition"]

    with Session(_db.engine) as sess:
        rows = sess.query(_db.Report).filter_by(student_id=world.mine_id) \
            .order_by(_db.Report.created_at.desc()).all()
    assert len(rows) == 3
    newest = rows[0]
    assert newest.report_date == date.today()
    assert newest.pdf_path.endswith("凭远Y4评测报告_林一.pdf")
    assert world.six_am_calls == [newest.id]


def test_legacy_generate_extract_failure(clients, world, monkeypatch):
    _stub_pipeline(monkeypatch, world, extract_rc=2)
    resp = clients["admin"].post(
        "/api/generate", data={"A2": (io.BytesIO(b"%PDF"), "a2.pdf")},
        headers={"X-CSRF-Token": CSRF})
    assert resp.status_code == 500
    assert "提取数据失败" in resp.get_json()["error"]


def test_legacy_generate_missing_output_pdf(clients, world, monkeypatch):
    _stub_pipeline(monkeypatch, world, write_pdf=False)
    for old in world.output_dir.glob("*.pdf"):
        old.unlink()
    resp = clients["admin"].post(
        "/api/generate", data={"A2": (io.BytesIO(b"%PDF"), "a2.pdf")},
        headers={"X-CSRF-Token": CSRF})
    assert resp.status_code == 500
    assert "未在 output/ 下找到 PDF" in resp.get_json()["error"]


# ===========================================================================
# 6. POST /api/chat
# ===========================================================================
def test_chat_empty_body_rejected(clients):
    resp = clients["admin"].post("/api/chat", json={},
                                 headers={"X-CSRF-Token": CSRF})
    assert resp.status_code == 400
    assert resp.get_json()["error"] == "消息不能为空"


def test_chat_success_strips_fence(clients, world, monkeypatch):
    (world.data_dir / "report_data.json").write_text(json.dumps(
        {"student": {"name": "林一"}, "schema_124": _schema()},
        ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(reports_api, "urlopen_with_retry",
                        lambda req, timeout=0: FakeHTTPResponse({
                            "choices": [{"message": {"content": "```markdown\n建议A\n```"}}]}))
    resp = clients["admin"].post("/api/chat", json={"message": "怎么看？"},
                                 headers={"X-CSRF-Token": CSRF})
    assert resp.status_code == 200
    assert resp.get_json() == {"ok": True, "reply": "建议A"}


def test_chat_provider_failure_is_500(clients, world, monkeypatch):
    def boom(req, timeout=0):
        raise OSError("no network")

    monkeypatch.setattr(reports_api, "urlopen_with_retry", boom)
    resp = clients["admin"].post("/api/chat", json={"message": "你好"},
                                 headers={"X-CSRF-Token": CSRF})
    assert resp.status_code == 500
    assert "AI 调用失败" in resp.get_json()["error"]


# ===========================================================================
# 7. /generate 与 /preview 页面
# ===========================================================================
def test_generate_page_roles(clients):
    assert clients["admin"].get("/generate").status_code == 200
    assert clients["alice"].get("/generate").status_code == 200
    assert clients["viewer"].get("/generate").status_code == 403
    assert clients["front"].get("/generate").status_code == 403
    anon = clients["anon"].get("/generate")
    assert anon.status_code == 302
    assert anon.headers["Location"].startswith("/login?next=")


def test_preview_renders_html(clients, world, monkeypatch):
    import generate as generate_module

    monkeypatch.setattr(reports_api, "apply_report_data", lambda: {})
    monkeypatch.setattr(generate_module, "build_view_data", lambda: {"student": "林一"})

    def fake_render(view_data, out_path):
        Path(out_path).write_text("<html>preview-ok</html>", encoding="utf-8")

    monkeypatch.setattr(generate_module, "render_html", fake_render)

    resp = clients["admin"].get("/preview")

    assert resp.status_code == 200
    assert "preview-ok" in resp.get_data(as_text=True)
    assert clients["viewer"].get("/preview").status_code == 403


# ===========================================================================
# 8. GET /output/<filename>
# ===========================================================================
def test_output_public_asset_anonymous(clients, world):
    (world.output_dir / "report_title_page.png").write_bytes(b"\x89PNG\r\n\x1a\nxx")
    resp = clients["anon"].get("/output/report_title_page.png")
    assert resp.status_code == 200
    assert resp.mimetype == "image/png"


def test_output_private_file_requires_login(clients, world):
    anon = clients["anon"].get("/output/凭远Y4评测报告_林一.pdf")
    assert anon.status_code == 302
    assert anon.headers["Location"].startswith("/login?next=")

    resp = clients["admin"].get("/output/凭远Y4评测报告_林一.pdf")
    assert resp.status_code == 200
    assert resp.mimetype == "application/pdf"
    assert resp.get_data() == b"%PDF-1.4 legacy"

    assert clients["admin"].get("/output/不存在.pdf").status_code == 404


def test_output_path_traversal_blocked(clients, world):
    (world.data_dir / "report_data.json").write_text('{"secret": 1}',
                                                     encoding="utf-8")
    for path in ("/output/../data/report_data.json",
                 "/output/..%2fdata%2freport_data.json"):
        resp = clients["admin"].get(path)
        assert resp.status_code == 404
        assert "secret" not in resp.get_data(as_text=True)


# ===========================================================================
# 9. 报告数据读接口
# ===========================================================================
def test_raw_full_payload_filters_hidden_codes(clients, world):
    resp = clients["admin"].get(f"/api/reports/{world.r_new}/raw")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["ok"] is True
    assert body["student_name"] == "林一"
    assert body["report_date"] == "2026-11-01"
    labels = [it["label"] for it in body["raw"]["schema_124"]]
    assert ORDER_LABEL in labels
    assert HIDDEN_LABEL not in labels
    assert body["raw"]["b3_detail"]["motivation_type"] == "目标驱动"


def test_raw_summary_account_blocked(clients, world):
    resp = clients["viewer"].get(f"/api/reports/{world.r_new}/raw")
    assert resp.status_code == 403
    assert resp.get_json()["error"] == "当前账号不能查看原始数据"


def test_summary_account_still_reads_items_and_interpretation(clients, world):
    """概要账号只被 /raw 与导出拦住；逐项研判、有效评价与 AI 解读照常返回。"""
    for leaf in ("evaluation", "qualification", "y4-signals"):
        resp = clients["viewer"].get(f"/api/reports/{world.r_new}/{leaf}")
        assert resp.status_code == 200, leaf
    text = clients["viewer"].get(f"/api/reports/{world.r_new}/evaluation").get_data(as_text=True)
    assert "已存解读-new" in text
    items = clients["viewer"].get(
        f"/api/reports/{world.r_new}/qualification").get_json()["items"]
    assert any(it.get("label") == HIDDEN_LABEL for it in items) is False


def test_raw_advisor_scope_and_unknown(clients, world):
    assert clients["bob"].get(f"/api/reports/{world.r_new}/raw").status_code == 403
    assert clients["bob"].get(f"/api/reports/{world.r_new}/raw").get_json()["error"] == \
        "无权访问该报告"
    assert clients["alice"].get(f"/api/reports/{world.r_new}/raw").status_code == 200
    resp = clients["admin"].get("/api/reports/99999/raw")
    assert resp.status_code == 404
    assert resp.get_json()["error"] == "报告不存在"
    assert clients["front"].get(f"/api/reports/{world.r_new}/raw").status_code == 403


def test_raw_download_is_json_attachment(clients, world):
    resp = clients["admin"].get(f"/api/reports/{world.r_new}/raw?download=1")
    assert resp.status_code == 200
    assert resp.mimetype == "application/json"
    disp = resp.headers["Content-Disposition"]
    assert disp.startswith("attachment;")
    assert "raw_data_" in disp
    assert "filename*=UTF-8''" in disp


# ===========================================================================
# 10. POST /api/reports/<id>/values
# ===========================================================================
def test_values_role_and_scope_matrix(clients, world):
    payload = {"edits": {"068": "7.0"}}
    assert clients["viewer"].post(f"/api/reports/{world.r_new}/values", json=payload,
                                  headers={"X-CSRF-Token": CSRF}).status_code == 403
    assert clients["front"].post(f"/api/reports/{world.r_new}/values", json=payload,
                                 headers={"X-CSRF-Token": CSRF}).status_code == 403
    assert clients["bob"].post(f"/api/reports/{world.r_new}/values", json=payload,
                               headers={"X-CSRF-Token": CSRF}).status_code == 403
    assert clients["admin"].post("/api/reports/99999/values", json=payload,
                                 headers={"X-CSRF-Token": CSRF}).status_code == 404
    assert clients["admin"].post(f"/api/reports/{world.r_new}/values", json={},
                                 headers={"X-CSRF-Token": CSRF}).get_json()["error"] == \
        "缺少 edits 对象"


def test_values_supports_b3_detail_edits(clients, world):
    resp = clients["admin"].post(
        f"/api/reports/{world.r_new}/values",
        json={"edits": {"b3d.motivation_type": "关系驱动"}},
        headers={"X-CSRF-Token": CSRF})
    assert resp.status_code == 200
    assert resp.get_json()["changed"] == ["b3d.motivation_type"]
    raw = _db.get_report_raw(world.r_new)["raw"]
    assert raw["b3_detail"]["motivation_type"] == "关系驱动"

    bad = clients["admin"].post(
        f"/api/reports/{world.r_new}/values",
        json={"edits": {"b3d.exec_items.0": "不是数字"}},
        headers={"X-CSRF-Token": CSRF})
    assert bad.status_code == 400
    assert "未知编号" in bad.get_json()["error"]


# ===========================================================================
# 11. POST /api/reports/<id>/regenerate
# ===========================================================================
def _stub_regen(monkeypatch, world, *, write_v2=True):
    monkeypatch.setattr(reports_api, "apply_report_data", lambda: {})

    def fake_main():
        (world.output_dir / "凭远Y4评测报告_林一.pdf").write_bytes(b"%PDF-1.4 v1")
        if write_v2:
            (world.output_dir / "凭远Y4评测报告_v2_林一.pdf").write_bytes(b"%PDF-1.4 v2")

    monkeypatch.setattr(reports_api._generate_module, "main", fake_main)


def test_regenerate_writes_snapshot_and_returns_v2(clients, world, monkeypatch):
    _stub_regen(monkeypatch, world)

    resp = clients["admin"].post(f"/api/reports/{world.r_new}/regenerate",
                                 headers={"X-CSRF-Token": CSRF})

    assert resp.status_code == 200, resp.get_data(as_text=True)[:300]
    assert resp.get_data() == b"%PDF-1.4 v2"
    assert resp.headers["X-V1-Filename"]
    written = json.loads((world.data_dir / "report_data.json").read_text(encoding="utf-8"))
    assert written["student"]["name"] == "林一"
    codes = {it["code"] for it in written["schema_124"]}
    assert "095" in codes  # 快照原样（隐藏只在读接口过滤）


def test_regenerate_conflict_and_errors(clients, world, monkeypatch):
    _stub_regen(monkeypatch, world)
    monkeypatch.setattr(reports_api, "_job_running", lambda: True)
    resp = clients["admin"].post(f"/api/reports/{world.r_new}/regenerate",
                                 headers={"X-CSRF-Token": CSRF})
    assert resp.status_code == 409

    monkeypatch.setattr(reports_api, "_job_running", lambda: False)
    with Session(_db.engine) as sess:
        sess.get(_db.Report, world.r_old).data_json = json.dumps({"student": {}})
        sess.commit()
    resp = clients["admin"].post(f"/api/reports/{world.r_old}/regenerate",
                                 headers={"X-CSRF-Token": CSRF})
    assert resp.status_code == 400
    assert "没有完整数据快照" in resp.get_json()["error"]

    assert clients["admin"].post("/api/reports/99999/regenerate",
                                 headers={"X-CSRF-Token": CSRF}).status_code == 404


def test_regenerate_missing_v2_is_500(clients, world, monkeypatch):
    _stub_regen(monkeypatch, world, write_v2=False)
    resp = clients["admin"].post(f"/api/reports/{world.r_new}/regenerate",
                                 headers={"X-CSRF-Token": CSRF})
    assert resp.status_code == 500
    assert "新版报告生成失败" in resp.get_json()["error"]


def test_regenerate_roles(clients, world, monkeypatch):
    _stub_regen(monkeypatch, world)
    assert clients["viewer"].post(f"/api/reports/{world.r_new}/regenerate",
                                  headers={"X-CSRF-Token": CSRF}).status_code == 403
    assert clients["bob"].post(f"/api/reports/{world.r_new}/regenerate",
                               headers={"X-CSRF-Token": CSRF}).status_code == 403
    assert clients["front"].post(f"/api/reports/{world.r_new}/regenerate",
                                 headers={"X-CSRF-Token": CSRF}).status_code == 403


# ===========================================================================
# 12. POST /api/reports/<id>/y4-2
# ===========================================================================
def test_y4_2_requires_b3(clients, world, monkeypatch):
    with Session(_db.engine) as sess:
        report = sess.get(_db.Report, world.r_old)
        raw = json.loads(report.data_json)
        raw["pdf_titles"] = []
        raw["schema_124"] = [it for it in raw["schema_124"]
                             if not it["code"].startswith("06")]
        report.data_json = json.dumps(raw, ensure_ascii=False)
        sess.commit()

    resp = clients["admin"].post(f"/api/reports/{world.r_old}/y4-2",
                                 headers={"X-CSRF-Token": CSRF})
    assert resp.status_code == 400
    assert "没有 B3 数据" in resp.get_json()["error"]


def test_y4_2_generates_pdf(clients, world, monkeypatch):
    if str(BASE_DIR / "new_iteration") not in sys.path:
        sys.path.insert(0, str(BASE_DIR / "new_iteration"))
    import render_y4_2
    monkeypatch.setattr(render_y4_2, "render_pdf",
                        lambda raw, out: Path(out).write_bytes(b"%PDF-1.4 y4-2"))

    resp = clients["admin"].post(f"/api/reports/{world.r_new}/y4-2",
                                 headers={"X-CSRF-Token": CSRF})

    assert resp.status_code == 200
    assert resp.mimetype == "application/pdf"
    assert resp.get_data() == b"%PDF-1.4 y4-2"
    assert "filename*=UTF-8''" in resp.headers["Content-Disposition"]
    assert (world.output_dir / "凭远Y4-2学习力报告_林一.pdf").exists()
    assert clients["viewer"].post(f"/api/reports/{world.r_new}/y4-2",
                                  headers={"X-CSRF-Token": CSRF}).status_code == 403


# ===========================================================================
# 13. GET /api/reports/<id>/evaluation
# ===========================================================================
def test_evaluation_uses_saved_interpretation(clients, world):
    resp = clients["admin"].get(f"/api/reports/{world.r_new}/evaluation")

    assert resp.status_code == 200
    assert resp.mimetype == "text/markdown"
    text = resp.get_data(as_text=True)
    assert "已存解读-new" in text
    assert HIDDEN_LABEL not in text
    assert ORDER_LABEL in text
    assert "filename*=UTF-8''" in resp.headers["Content-Disposition"]


def test_evaluation_generates_missing_interpretation(clients, world, monkeypatch):
    calls = []
    monkeypatch.setattr(reports_api, "_generate_interpretation_for_report",
                        lambda rid: (calls.append(rid) or ("即时解读内容", None)))

    resp = clients["admin"].get(f"/api/reports/{world.r_old}/evaluation")

    assert resp.status_code == 200
    assert "即时解读内容" in resp.get_data(as_text=True)
    assert calls == [world.r_old]


def test_evaluation_ai_failure(clients, world, monkeypatch):
    monkeypatch.setattr(reports_api, "_generate_interpretation_for_report",
                        lambda rid: (None, "AI 调用失败: 超时"))
    resp = clients["admin"].get(f"/api/reports/{world.r_old}/evaluation")
    assert resp.status_code == 500
    assert resp.get_json()["error"] == "AI 调用失败: 超时"


# ===========================================================================
# 14. POST /api/reports/<id>/interpret
# ===========================================================================
def test_interpret_saves_reply(clients, world, monkeypatch):
    monkeypatch.setattr(reports_api, "urlopen_with_retry",
                        lambda req, timeout=0: FakeHTTPResponse({
                            "choices": [{"message": {"content": "原始回复"}}]}))
    monkeypatch.setattr(reports_api, "_finalize_y4_interpretation",
                        lambda text, key: "整理后的解读")

    resp = clients["admin"].post(f"/api/reports/{world.r_old}/interpret",
                                 json={}, headers={"X-CSRF-Token": CSRF})

    assert resp.status_code == 200
    assert resp.get_json() == {"ok": True, "reply": "整理后的解读"}
    assert _db.get_report_raw(world.r_old)["interpretation"] == "整理后的解读"


def test_interpret_provider_failure(clients, world, monkeypatch):
    def boom(req, timeout=0):
        raise OSError("down")

    monkeypatch.setattr(reports_api, "urlopen_with_retry", boom)
    resp = clients["admin"].post(f"/api/reports/{world.r_new}/interpret",
                                 json={}, headers={"X-CSRF-Token": CSRF})
    assert resp.status_code == 500
    assert "AI 调用失败" in resp.get_json()["error"]
    assert _db.get_report_raw(world.r_new)["interpretation"] == "已存解读-new"


# ===========================================================================
# 15. qualification / y4-signals / protocol-md / y4-json / e4-protocol
# ===========================================================================
def test_qualification_payload(clients, world):
    resp = clients["admin"].get(f"/api/reports/{world.r_new}/qualification")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["ok"] is True
    assert set(("items", "student", "summary", "mapping_done",
                "per_code_eval_options", "report")) <= set(body)
    assert body["report"]["id"] == world.r_new
    labels = [it.get("label") for it in body["items"]]
    assert HIDDEN_LABEL not in labels
    assert clients["admin"].get("/api/reports/99999/qualification").status_code == 404


def test_y4_signals_payload(clients, world):
    resp = clients["admin"].get(f"/api/reports/{world.r_new}/y4-signals")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["ok"] is True
    assert body["report"]["id"] == world.r_new
    assert body["report"]["report_date"] == "2026-11-01"
    assert isinstance(body["result"], dict)
    assert clients["viewer"].get(f"/api/reports/{world.r_new}/y4-signals").status_code == 200


def test_protocol_md_attachment(clients, world):
    resp = clients["admin"].post(
        f"/api/reports/{world.r_new}/protocol-md",
        json={"items": _schema(), "include_raw": True, "interpretation": "覆盖解读"},
        headers={"X-CSRF-Token": CSRF})

    assert resp.status_code == 200
    assert resp.mimetype == "text/markdown"
    text = resp.get_data(as_text=True)
    assert "覆盖解读" in text
    assert "已存解读-new" not in text
    assert "filename*=UTF-8''" in resp.headers["Content-Disposition"]


def test_y4_json_payload(clients, world):
    resp = clients["admin"].post(
        f"/api/reports/{world.r_new}/y4-json",
        json={"items": _schema(), "interpretation": "导出解读"},
        headers={"X-CSRF-Token": CSRF})

    assert resp.status_code == 200
    body = resp.get_json()
    assert body["ok"] is True
    assert body["filename"] == "Y4数据_林一.json"
    assert body["json"]["meta"]["student"] == "林一"
    assert body["json"]["meta"]["protocol"] == "Y4-v2.0"
    assert body["json"]["ai_interpretation"] == "导出解读"
    assert set(body["json"]["dimensions"]) == {"心力", "精力", "学习力", "生涯力"}


def test_e4_protocol_core_result(clients, world, monkeypatch):
    seen = {}

    def fake_core(items, include_raw, interpretation, student, student_name):
        seen.update(items=items, include_raw=include_raw,
                    interpretation=interpretation, student_name=student_name)
        return {"content_md": "# E4", "stats": {"n": len(items)},
                "list_placement": [], "student_name": student_name}

    monkeypatch.setattr(reports_api, "_generate_e4_protocol_core", fake_core)

    resp = clients["admin"].post(
        f"/api/reports/{world.r_new}/e4-protocol",
        json={"items": _schema(), "include_raw": True},
        headers={"X-CSRF-Token": CSRF})

    assert resp.status_code == 200
    assert resp.get_json()["content_md"] == "# E4"
    assert seen["interpretation"] == "已存解读-new"
    assert seen["student_name"] == "林一"


# ===========================================================================
# 16. DELETE /api/reports/<id>
# ===========================================================================
def test_delete_report_effects(clients, world):
    pdf_files = [p for p in world.output_dir.glob("*.pdf")]

    resp = clients["admin"].delete(f"/api/reports/{world.r_new}",
                                   headers={"X-CSRF-Token": CSRF})
    assert resp.status_code == 200
    assert resp.get_json() == {"ok": True}

    assert _db.get_report_raw(world.r_new) is None
    with Session(_db.engine) as sess:
        assert sess.get(_db.SixAmProfile, world.six_id) is None
        minutes = sess.get(_db.MeetingMinutes, world.minutes_id)
        assert minutes is not None and minutes.report_id is None
    # 磁盘产物不随报告删除（旧 PDF 仍留在 output/）
    assert all(p.exists() for p in pdf_files)
    assert world.legacy_pdf.exists()


def test_delete_unknown_report_returns_ok(clients):
    resp = clients["admin"].delete("/api/reports/99999",
                                   headers={"X-CSRF-Token": CSRF})
    assert resp.status_code == 200
    assert resp.get_json() == {"ok": True}


def test_delete_roles(clients, world):
    for who in ("viewer", "front", "bob"):
        assert clients[who].delete(f"/api/reports/{world.r_new}",
                                   headers={"X-CSRF-Token": CSRF}).status_code == 403
    assert _db.get_report_raw(world.r_new) is not None


# ===========================================================================
# 17. GET /api/export
# ===========================================================================
def test_export_csv_for_admin(clients, world):
    resp = clients["admin"].get("/api/export")

    assert resp.status_code == 200
    assert resp.mimetype == "text/csv"
    raw = resp.get_data()
    assert not raw.startswith(b"\xef\xbb\xbf"), "CSV 无 BOM（Excel 中文编码风险）"
    lines = resp.get_data(as_text=True).splitlines()
    assert lines[0].startswith("报告ID,学生姓名,性别,年级,报告日期,PDF路径")
    assert len(lines) == 4  # 表头 + 3 条报告
    assert any("林一" in line for line in lines)
    assert any("陈二" in line for line in lines)


def test_export_advisor_scope(clients, world):
    text = clients["alice"].get("/api/export").get_data(as_text=True)
    assert "林一" in text
    assert "陈二" not in text


def test_export_summary_and_empty(clients, world):
    resp = clients["viewer"].get("/api/export")
    assert resp.status_code == 403
    assert resp.get_json()["error"] == "当前账号不能导出"
    assert clients["front"].get("/api/export").status_code == 403

    with Session(_db.engine) as sess:
        ids = [row[0] for row in sess.query(_db.Report.id).all()]
    for rid in ids:
        _db.delete_report(rid)
    resp = clients["admin"].get("/api/export")
    assert resp.status_code == 404
    assert resp.get_json()["error"] == "暂无数据"


# ===========================================================================
# 18. 跨单契约：旧记录 PDF、报告选择、删除后的轮次
# ===========================================================================
def test_legacy_record_advertises_pdf_it_cannot_serve(clients, world):
    """F10-01 复现：旧批量记录 pdf_ready=true，但 /y4/build/file 404。"""
    status = clients["admin"].get("/students/Y4-1101/api/y4/status")
    assert status.status_code == 200
    body = status.get_json()
    assert body["report_id"] == world.r_new          # created_at 最新的那条
    assert body["build"]["pdf_ready"] is True        # 来自 reports.pdf_path

    download = clients["admin"].get("/students/Y4-1101/api/y4/build/file")
    assert download.status_code == 404
    assert download.get_json()["error"] == "报告还没有生成"


def test_report_selection_rules_disagree(clients, world):
    """F10-02 复现：旧接口按 created_at，SPA 按 report_date。"""
    legacy = clients["admin"].get("/students/Y4-1101/api/reports").get_json()
    legacy_ids = [r["id"] for r in legacy["reports"]]
    assert legacy_ids[0] == world.r_new              # created_at 新

    spa = clients["admin"].get("/api/profiling/students/Y4-1101/y4").get_json()
    assert spa["report"]["id"] == world.r_old        # report_date 新
    assert spa["report"]["id"] != legacy_ids[0]

    # 报告与文件 tab 的 Y4 行读 /y4/status（created_at），与同页 6AM/概览不同源
    status = clients["admin"].get("/students/Y4-1101/api/y4/status").get_json()
    assert status["report_id"] == world.r_new


def test_deleted_report_leaves_round_build_downloadable(clients, world):
    """删除报告后：轮次仍指向已删报告，build/file 仍能取到旧成品。"""
    v2 = world.output_dir / "凭远Y4评测报告_v2_林一.pdf"
    v2.write_bytes(b"%PDF-1.4 built-v2")
    state = {
        "slots": {s: {"state": "done", "has_data": True, "read_at": None}
                  for s in ("A2", "B3", "B4", "B6")},
        "build": {"state": "done", "v2_path": str(v2), "v1_path": "",
                  "student_name": "林一", "built_at": "2026-11-26T09:00:00"},
    }
    round_id = y4_upload.create_round(world.mine_id, "admin", world.r_new, state)

    assert clients["admin"].delete(f"/api/reports/{world.r_new}",
                                   headers={"X-CSRF-Token": CSRF}).status_code == 200

    status = clients["admin"].get("/students/Y4-1101/api/y4/status").get_json()
    assert status["round_id"] == round_id
    assert status["report_id"] is None               # 已删报告不再对外声称
    assert status["build"]["pdf_ready"] is False     # 界面显示「尚未生成」

    resp = clients["admin"].get("/students/Y4-1101/api/y4/build/file")
    assert resp.status_code == 200                   # 但直链仍返回旧成品
    assert resp.get_data() == b"%PDF-1.4 built-v2"


def test_deleted_report_falls_back_to_previous_report(clients, world):
    assert clients["admin"].delete(f"/api/reports/{world.r_new}",
                                   headers={"X-CSRF-Token": CSRF}).status_code == 200
    status = clients["admin"].get("/students/Y4-1101/api/y4/status").get_json()
    assert status["report_id"] == world.r_old
    legacy = clients["admin"].get("/students/Y4-1101/api/reports").get_json()
    assert [r["id"] for r in legacy["reports"]] == [world.r_old]


# ===========================================================================
# 19. 方法与状态矩阵
# ===========================================================================
def test_method_matrix(clients, world):
    url = f"/api/reports/{world.r_new}"
    options = clients["admin"].open(url, method="OPTIONS")
    assert options.status_code == 200
    assert "DELETE" in options.headers.get("Allow", "")

    assert clients["admin"].post(f"/api/reports/{world.r_new}/raw",
                                 headers={"X-CSRF-Token": CSRF}).status_code == 405
    assert clients["admin"].get(f"/api/reports/{world.r_new}/values").status_code == 405
    assert clients["admin"].get("/api/upload/chunk").status_code == 405
    assert clients["admin"].post("/api/generate/result",
                                 headers={"X-CSRF-Token": CSRF}).status_code == 405
    assert clients["admin"].head(f"/api/reports/{world.r_new}/raw").status_code == 200
