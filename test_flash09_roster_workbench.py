# -*- coding: utf-8 -*-
"""Flash 09 学生名单与工作台：接口审计的运行时契约测试。

覆盖 inventory「Flash 09 Student roster and profiling workbench」的 13 条规则 / 14 个方法绑定
（/app/students、/app/workbench 由 staff SPA 承接），以及预约面板的学生搜索：

  GET         /api/profiling/students          POST   /api/profiling/students
  GET/DELETE  /api/profiling/students/<code>
  GET         /api/profiling/students/<code>/progress | /schedule | /y4
  GET         /api/profiling/workbench
  GET         /api/students                    PUT/DELETE /api/students/<id>
  GET         /api/students/search             GET /students | /workspace

全部运行在 tmp_path 独立 SQLite；学生、职员与预约均为合成数据。
标了 ``xfail`` 的用例复现已记录的问题（F09-01…F09-05），修复后转为 XPASS。
"""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import insert, select

import app_utils
import db as _db
import growth_talk_store as _gt  # noqa: F401  注册 copilot 表
import questionnaire_store as _qs
import y4_upload  # noqa: F401  注册 y4_rounds 表

PASSWORD = "pw-123456"
ROSTER = "/api/profiling/students"
WORKBENCH = "/api/profiling/workbench"


@pytest.fixture()
def world(tmp_path, monkeypatch):
    engine = _db.create_engine(f"sqlite:///{tmp_path}/flash09.db")
    _db.Base.metadata.create_all(engine)
    _qs.ensure_indexes(bind=engine)
    monkeypatch.setattr(_db, "engine", engine)
    monkeypatch.setattr(_qs, "engine", engine)
    app_utils._SESSION_USER_CACHE.clear()
    _db.ensure_locations()
    locs = {l["name"]: l["id"] for l in _db.list_locations()}
    yield {"engine": engine, "sh": locs["上海"], "bj": locs["北京"]}
    engine.dispose()
    app_utils._SESSION_USER_CACHE.clear()


@pytest.fixture()
def app():
    import app as app_module
    application = app_module.create_app()
    application.config["TESTING"] = True
    return application


def client(app, user_id=None, role="", advisor=""):
    c = app.test_client()
    with c.session_transaction() as s:
        if user_id:
            s["user_id"] = user_id
            s["role"] = role
            s["advisor_name"] = advisor
    return c


_USER_SEQ = {"n": 0}


def user(role, advisor="", scope=None, detail=None, offices=None):
    _USER_SEQ["n"] += 1
    return _db.create_user("f09_%s_%d" % (role, _USER_SEQ["n"]), PASSWORD, role,
                           advisor_name=advisor, student_scope=scope,
                           detail_level=detail, office_ids=offices)


def code_of(sid):
    with _db.Session(_db.engine) as s:
        return s.get(_db.Student, sid).student_code


def booking(sid, when, location_id, status="pending"):
    bid = _db.add_booking("x", when, student_id=sid, advisor_name="甲顾问",
                          location_id=location_id)
    with _db.Session(_db.engine) as s:
        s.execute(_db.Booking.__table__.update().where(_db.Booking.id == bid)
                  .values(status=status))
        s.commit()
    return bid


# ── 1. 名单：范围、分页、同名、阶段筛选 ─────────────────────────────────
def test_roster_scope_pagination_and_same_names(world, app):
    mine = _db.create_student("王小明", school="示例中学", advisor_name="甲顾问")
    twin = _db.create_student("王小明", school="另一中学", advisor_name="乙顾问")
    for i in range(5):
        _db.create_student("批量%02d" % i, school="示例中学", advisor_name="甲顾问")
    adv = user("advisor", advisor="甲顾问", scope="own")
    admin = user("admin")

    body = client(app, adv, "advisor", "甲顾问").get(ROSTER, query_string={"per_page": 3}).get_json()
    assert body["ok"] is True
    assert body["total"] == 6 and body["per_page"] == 3 and body["page"] == 1
    assert len(body["rows"]) == 3
    codes = {r["code"] for r in body["rows"]}
    assert code_of(twin) not in codes          # 别的顾问名下不可见
    assert sum(body["counts"].values()) == 6   # 分桶计数覆盖全部可见学生
    assert set(body["counts"]) == set(__import__("profiling_stages").STAGE_KEYS) | {"done"}

    twins = client(app, admin, "admin").get(ROSTER, query_string={"q": "王小明"}).get_json()
    assert twins["total"] == 2
    assert len({r["code"] for r in twins["rows"]}) == 2   # 同名靠编号区分

    capped = client(app, admin, "admin").get(ROSTER, query_string={"per_page": 9999}).get_json()
    assert capped["per_page"] == 200
    empty = client(app, admin, "admin").get(ROSTER, query_string={"page": 99}).get_json()
    assert empty["rows"] == [] and empty["total"] == 7
    bad = client(app, admin, "admin").get(ROSTER, query_string={"stage": "pending_approval"})
    assert bad.status_code == 400 and bad.get_json()["error"] == "未知阶段"


def test_roster_pinyin_search_and_sort(world, app):
    _db.create_student("王小明", school="示例中学", advisor_name="甲顾问")
    _db.create_student("张三", school="示例中学", advisor_name="甲顾问")
    c = client(app, user("admin"), "admin")
    body = c.get(ROSTER, query_string={"q": "wangxiaoming"}).get_json()
    assert [r["name"] for r in body["rows"]] == ["王小明"]
    body = c.get(ROSTER, query_string={"q": "zhangsan"}).get_json()
    assert [r["name"] for r in body["rows"]] == ["张三"]
    body = c.get(ROSTER, query_string={"sort": "name", "q": "a"}).get_json()
    assert body["rows"] == [] or body["rows"][0]["name"] in ("王小明", "张三")


def test_signed_out_and_front_desk_are_refused(world, app):
    anon = app.test_client()
    for path in (ROSTER, WORKBENCH, "/api/students", "/api/students/search?q=x"):
        assert anon.get(path).status_code == 401
    front = client(app, user("front", offices=[world["sh"]]), "front")
    assert front.get(ROSTER).status_code == 403


# ── 2. 建档与两种删除 ────────────────────────────────────────────────
def test_create_student_contract(world, app):
    adv = user("advisor", advisor="甲顾问", scope="own")
    c = client(app, adv, "advisor", "甲顾问")
    r = c.post(ROSTER, json={"name": "  新学生  ", "school": "示例中学",
                             "advisor_name": "乙顾问"})
    assert r.status_code == 201
    body = r.get_json()["student"]
    assert body["name"] == "新学生" and body["code"].startswith("Y4-")
    assert body["advisor_name"] == "甲顾问"      # 名下顾问只能建在自己名下
    assert c.post(ROSTER, json={"name": "   "}).status_code == 400
    assert c.post(ROSTER, json={"name": "长" * 101}).status_code == 400
    assert client(app, user("viewer"), "viewer").post(ROSTER, json={"name": "只读"}).status_code == 403


def test_delete_by_code_guards_y4(world, app):
    admin = client(app, user("admin"), "admin")
    plain_code = code_of(_db.create_student("可删", advisor_name="甲顾问"))
    assert admin.delete(ROSTER + "/" + plain_code).get_json() == {"ok": True}
    assert admin.delete(ROSTER + "/" + plain_code).status_code == 404

    with_report = _db.create_student("有报告", advisor_name="甲顾问")
    _db.add_report(with_report, date(2026, 10, 2), "x.pdf", "{}")
    blocked = admin.delete(ROSTER + "/" + code_of(with_report))
    assert blocked.status_code == 409 and "Y4" in blocked.get_json()["error"]

    draft = _db.create_student("只上传未读取", advisor_name="甲顾问")
    with _db.Session(_db.engine) as s:
        s.execute(y4_upload.Y4Round.__table__.insert().values(student_id=draft, state_json="{}"))
        s.commit()
    kept = admin.delete(ROSTER + "/" + code_of(draft))
    assert kept.status_code == 409


@pytest.mark.xfail(reason="F09-02 旧版 /api/students/<id> 删除绕过 Y4 保护并留下孤儿轮次", strict=False)
def test_legacy_delete_respects_y4_guard(world, app):
    admin = client(app, user("admin"), "admin")
    sid = _db.create_student("旧版删除", advisor_name="甲顾问")
    with _db.Session(_db.engine) as s:
        s.execute(y4_upload.Y4Round.__table__.insert().values(student_id=sid, state_json="{}"))
        s.commit()
    assert admin.delete("/api/students/%d" % sid).status_code == 409


# ── 3. 档案读取与字段权限 ────────────────────────────────────────────
def test_detail_masks_contacts_for_summary(world, app):
    sid = _db.create_student("概要", school="示例中学", advisor_name="甲顾问")
    with _db.Session(_db.engine) as s:
        st = s.get(_db.Student, sid)
        st.email, st.phone = "synthetic@example.test", "13800000000"
        s.commit()
    summary = client(app, user("advisor", advisor="甲顾问", scope="own", detail="summary"),
                     "advisor", "甲顾问")
    body = summary.get(ROSTER + "/" + code_of(sid)).get_json()
    assert body["student"]["email"] == "" and body["student"]["phone"] == ""
    assert body["permissions"] == {"can_write": True, "is_admin": False,
                                   "full": False, "can_review": False}
    full = client(app, user("admin"), "admin").get(ROSTER + "/" + code_of(sid)).get_json()
    assert full["student"]["email"] == "synthetic@example.test"
    assert full["permissions"]["full"] is True


def test_scope_denials_return_404(world, app):
    mine = _db.create_student("我的", advisor_name="甲顾问")
    other = _db.create_student("别人的", advisor_name="乙顾问")
    c = client(app, user("advisor", advisor="甲顾问", scope="own"), "advisor", "甲顾问")
    for suffix in ("", "/progress", "/schedule"):
        assert c.get(ROSTER + "/" + code_of(other) + suffix).status_code == 404
        assert c.get(ROSTER + "/" + code_of(mine) + suffix).status_code == 200
    assert c.get(ROSTER + "/Y4-9999").status_code == 404


# ── 4. 工作台：范围、队列、待分配 ────────────────────────────────────
def test_workbench_mode_and_permissions(world, app):
    _db.create_student("甲学生", advisor_name="甲顾问")
    _db.create_student("乙学生", advisor_name="乙顾问")
    admin = client(app, user("admin"), "admin").get(WORKBENCH).get_json()
    assert admin["mode"] == "all" and admin["can_switch"] is False
    assert admin["bound_advisor"] == ""      # 未绑定顾问：页面标签依赖此字段
    assert admin["permissions"] == {"can_write": True, "full": True}

    own = client(app, user("advisor", advisor="甲顾问", scope="own"),
                 "advisor", "甲顾问").get(WORKBENCH).get_json()
    assert own["mode"] == "mine" and own["can_switch"] is False
    assert own["counts"]["booking"] == 1

    both = client(app, user("advisor", advisor="乙顾问", scope="all"), "advisor", "乙顾问")
    assert both.get(WORKBENCH).get_json()["can_switch"] is True
    assert both.get(WORKBENCH + "?mode=all").get_json()["mode"] == "all"

    viewer = client(app, user("viewer"), "viewer").get(WORKBENCH).get_json()
    assert viewer["permissions"]["can_write"] is False and viewer["job"] is None


def test_workbench_queue_and_assign_office_scope(world, app):
    sid = _db.create_student("待确认", advisor_name="甲顾问")
    qid = None
    with _db.Session(_db.engine) as s:
        qid = s.execute(insert(_qs.Questionnaire).values(
            code="QF9", title="虚构问卷", schema_json="{}")).lastrowid
        s.execute(insert(_qs.Assignment).values(student_id=sid, questionnaire_id=qid,
                                                status="pending", created_at=datetime(2026, 11, 1)))
        s.commit()
    sh_student = _db.create_student("上海生", advisor_name="甲顾问")
    bj_student = _db.create_student("北京生", advisor_name="甲顾问")
    sh_booking = booking(sh_student, datetime.now() + timedelta(days=1), world["sh"])
    booking(bj_student, datetime.now() + timedelta(days=1), world["bj"])

    scoped_admin = client(app, user("admin", offices=[world["sh"]]), "admin")
    body = scoped_admin.get(WORKBENCH).get_json()
    kinds = [i["kind"] for i in body["queue"]]
    assert "confirm" in kinds and "flag" not in kinds
    assert [p["booking_id"] for p in body["pending_assignments"]] == [sh_booking]

    schedule = scoped_admin.get(ROSTER + "/" + code_of(sh_student) + "/schedule").get_json()
    assert schedule["can_assign"] is True
    assert [b["can_assign"] for b in schedule["bookings"]] == [True]
    other = scoped_admin.get(ROSTER + "/" + code_of(bj_student) + "/schedule").get_json()
    assert [b["can_assign"] for b in other["bookings"]] == [False]   # 未授权办公室不可分配

    with _db.Session(_db.engine) as s:
        s.execute(_qs.Assignment.__table__.update()
                  .where(_qs.Assignment.student_id == sid).values(status="submitted"))
        s.commit()
    after = scoped_admin.get(WORKBENCH).get_json()
    assert ["confirm" for i in after["queue"] if i["kind"] == "confirm"] == []


# ── 5. 预约面板的学生搜索（09 的起点）────────────────────────────────
def test_student_search_shape_and_scope(world, app):
    a = _db.create_student("王小明", school="示例中学", advisor_name="甲顾问")
    b = _db.create_student("王小明", school="另一中学", advisor_name="乙顾问")
    admin = client(app, user("admin"), "admin")
    hits = admin.get("/api/students/search", query_string={"q": "王小明"}).get_json()["students"]
    assert {h["student_code"] for h in hits} == {code_of(a), code_of(b)}
    assert set(hits[0]) == {"name", "student_code", "school", "advisor_name"}
    assert admin.get("/api/students/search", query_string={"q": "  "}).get_json()["students"] == []

    adv = client(app, user("advisor", advisor="甲顾问", scope="own"), "advisor", "甲顾问")
    scoped = adv.get("/api/students/search", query_string={"q": "王小明"}).get_json()["students"]
    assert [h["student_code"] for h in scoped] == [code_of(a)]


@pytest.mark.xfail(reason="F09-05 预约搜索不支持拼音/顾问，且静默截断 8 条", strict=False)
def test_booking_search_matches_roster_semantics(world, app):
    for i in range(9):
        _db.create_student("同名测试", school="示例中学", advisor_name="甲顾问")
    c = client(app, user("admin"), "admin")
    hits = c.get("/api/students/search", query_string={"q": "同名测试"}).get_json()["students"]
    assert len(hits) == 9
    assert c.get("/api/students/search", query_string={"q": "zhangsan"}).get_json()["students"]


# ── 6. 档案编辑与 Y4 摘要 ────────────────────────────────────────────
def test_rename_validation_and_ownership(world, app):
    mine = _db.create_student("原名", school="示例中学", advisor_name="甲顾问")
    adv = client(app, user("advisor", advisor="甲顾问", scope="own"), "advisor", "甲顾问")
    assert adv.put("/api/students/%d" % mine, json={"name": "  "}).status_code == 400
    assert adv.put("/api/students/%d" % mine, json={}).status_code == 400
    ok = adv.put("/api/students/%d" % mine, json={"name": "改名后", "school": "新学校"})
    assert ok.status_code == 200 and ok.get_json()["student"]["name"] == "改名后"
    other = _db.create_student("别人的", advisor_name="乙顾问")
    # 名下顾问看不到别人的档案：学生归属校验先于存在性判断，统一 403，避免枚举
    assert adv.put("/api/students/%d" % other, json={"name": "越权"}).status_code == 403
    assert adv.put("/api/students/999999", json={"name": "无"}).status_code == 403
    admin = client(app, user("admin"), "admin")
    assert admin.put("/api/students/999999", json={"name": "无"}).status_code == 404


@pytest.mark.xfail(reason="F09-03 PUT 不校验长度且允许顾问把学生转给他人（随后自己失去访问）",
                   strict=False)
def test_rename_length_and_attribution_are_guarded(world, app):
    sid = _db.create_student("原名", advisor_name="甲顾问")
    adv = client(app, user("advisor", advisor="甲顾问", scope="own"), "advisor", "甲顾问")
    assert adv.put("/api/students/%d" % sid, json={"name": "长" * 300}).status_code == 400
    assert adv.put("/api/students/%d" % sid, json={"advisor_name": "乙顾问"}).status_code == 403


def test_y4_summary_shape(world, app):
    sid = _db.create_student("Y4学生", advisor_name="甲顾问")
    empty = client(app, user("admin"), "admin").get(ROSTER + "/" + code_of(sid) + "/y4")
    assert empty.get_json() == {"ok": True, "report": None, "dims": [], "signals": None,
                                "items": []}
    import json
    _db.add_report(sid, date(2026, 10, 2), "x.pdf", json.dumps({
        "student": {"name": "Y4学生"},
        "schema_124": [{"code": "002", "label": "认知能力百分位", "value": "90", "source_pdf": "a"},
                       {"code": "011", "label": "情绪稳定性-自尊得分", "value": "3", "source_pdf": "a"}]},
        ensure_ascii=False))
    body = client(app, user("admin"), "admin").get(ROSTER + "/" + code_of(sid) + "/y4").get_json()
    assert [d["name"] for d in body["dims"]] == ["心力", "精力", "学习力", "生涯力"]
    assert set(body["signals"]) == {"强干预", "弱干预", "强潜能", "弱潜能"}
    assert {i["code"] for i in body["items"]} == {"002", "011"}
    assert all(set(i) == {"code", "label", "value", "dimension", "eval"} for i in body["items"])


@pytest.mark.xfail(reason="F09-04 报告无 Y4 条目时仍返回 34 条「弱潜能」", strict=False)
def test_y4_without_items_reports_no_signals(world, app):
    import json
    sid = _db.create_student("空报告", advisor_name="甲顾问")
    _db.add_report(sid, date(2026, 10, 2), "x.pdf",
                   json.dumps({"student": {"name": "空报告"}, "schema_124": []}))
    body = client(app, user("admin"), "admin").get(ROSTER + "/" + code_of(sid) + "/y4").get_json()
    assert body["items"] == []
    assert body["signals"] is None or not any(body["signals"].values())


# ── 7. 页面与旧版名单 ───────────────────────────────────────────────
def test_pages_render_for_roles(world, app):
    _db.create_student("页面学生", advisor_name="甲顾问")
    assert client(app, user("admin"), "admin").get("/students").status_code == 200
    assert client(app, user("viewer"), "viewer").get("/students").status_code == 200
    assert client(app, user("admin"), "admin").get("/workspace").status_code == 200
    assert client(app, user("viewer"), "viewer").get("/workspace").status_code == 200
    assert app.test_client().get("/students").status_code == 302


def test_legacy_list_has_no_pagination(world, app):
    for i in range(3):
        _db.create_student("旧版%02d" % i, advisor_name="甲顾问")
    c = client(app, user("admin"), "admin")
    body = c.get("/api/students", query_string={"per_page": 1}).get_json()
    assert len(body["students"]) == 3          # 旧版接口忽略分页参数
    assert {"stage", "stage_days", "report_count", "minutes_count"} <= set(body["students"][0])
    import pipeline
    assert body["students"][0]["stage"] in pipeline.STAGE_KEYS   # 旧版用待办优先级阶段
    assert c.get("/api/students?stage=nope").get_json()["students"] == []
    with _db.Session(_db.engine) as s:
        assert s.execute(select(_db.Student.id)).all()
