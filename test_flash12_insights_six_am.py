# -*- coding: utf-8 -*-
"""Flash 12 验收：洞察与 6AM（21 条路由）的权限、载荷契约与零数据行为。

覆盖 dashboard（页面 / 统计 / AI 洞察）、6AM 模型与导出、档案/生成/输入/评议、
概览、全量重算、规则重定向页与 Y4 研判页。

全部使用临时 SQLite、合成学生与报告；dashboard 的模型调用固定打桩，
不连接任何外部服务，也不读取真实库。
"""
from __future__ import annotations

import json
import re
from datetime import date
from types import SimpleNamespace

import pytest
from flask import Flask

import app_utils
import db as _db
import six_am
from blueprints import insights as insights_bp

CSRF = "flash12-csrf"
DIMS = ("A1", "A2", "A3", "A4", "A5")


# ---------------------------------------------------------------------------
# 夹具
# ---------------------------------------------------------------------------
@pytest.fixture()
def env(tmp_path, monkeypatch):
    import questionnaire_store as qs
    from sqlalchemy import create_engine

    engine = create_engine(f"sqlite:///{tmp_path}/flash12.db")
    _db.Base.metadata.create_all(engine)
    qs.ensure_indexes(bind=engine)
    monkeypatch.setattr(_db, "engine", engine)
    monkeypatch.setattr(qs, "engine", engine)
    app_utils._SESSION_USER_CACHE.clear()

    ids = SimpleNamespace(
        admin=_db.create_user("f12-admin", "pw-123456", "admin", display_name="管理员甲"),
        mine=_db.create_user("f12-mine", "pw-123456", "advisor", advisor_name="Mine",
                             display_name="顾问甲"),
        summary=_db.create_user("f12-sum", "pw-123456", "advisor", advisor_name="Mine",
                                detail_level="summary", display_name="顾问乙"),
        other=_db.create_user("f12-other", "pw-123456", "advisor", advisor_name="Other",
                              display_name="顾问丙"),
        viewer=_db.create_user("f12-view", "pw-123456", "viewer", display_name="只读丁"),
        front=_db.create_user("f12-front", "pw-123456", "front", office_id=1),
    )
    app_utils._SESSION_USER_CACHE.clear()

    root = insights_bp.__file__.rsplit("/blueprints/", 1)[0]
    app = Flask(__name__, template_folder=root + "/templates")
    app.secret_key = "test"
    app.config["TESTING"] = True
    app.register_blueprint(insights_bp.bp)
    app.jinja_env.filters["dt_short"] = app_utils.dt_short
    app.context_processor(lambda: {"csrf_token": lambda: CSRF})
    app_utils.register_admin_context(app)
    app_utils.register_front_desk_guard(app)

    yield SimpleNamespace(app=app, engine=engine, **vars(ids))
    app_utils._SESSION_USER_CACHE.clear()
    engine.dispose()


def cli(env, key):
    role = {"admin": "admin", "viewer": "viewer", "front": "front"}.get(key, "advisor")
    advisor = {"mine": "Mine", "summary": "Mine", "other": "Other"}.get(key, "")
    names = {"admin": "管理员甲", "mine": "顾问甲", "summary": "顾问乙",
             "other": "顾问丙", "viewer": "只读丁", "front": "前台"}
    c = env.app.test_client()
    with c.session_transaction() as s:
        s["user_id"] = getattr(env, key)
        s["role"] = role
        s["advisor_name"] = advisor
        s["display_name"] = names[key]
        s["_csrf_token"] = CSRF
    return c


def anon(env):
    return env.app.test_client()


def post(c, path, json_body=None):
    return c.post(path, json=json_body or {}, headers={"X-CSRF-Token": CSRF})


def mk_student(name, advisor="Mine", grade="高二"):
    return _db.create_student(name, grade=grade, school="示例中学", advisor_name=advisor)


def raw_for(name, autonomy="偏低"):
    return {
        "student": {"name": name, "grade": "高二"},
        "schema_124": [
            {"code": "100", "label": "自驱力-自主性", "value": "5.2"},
            {"code": "1000", "label": "自驱力-自主性结果档位", "value": autonomy},
        ],
    }


def mk_report(sid, name="虚构学生", when=date(2026, 10, 18), autonomy="偏低", path="f.pdf"):
    return _db.add_report(sid, when, path, json.dumps(raw_for(name, autonomy), ensure_ascii=False))


def case(advisor="Mine", name="虚构学生", autonomy="偏低"):
    """学生 + 最新报告（未生成 6AM）。"""
    sid = mk_student(name, advisor=advisor)
    rid = mk_report(sid, name=name, autonomy=autonomy)
    return sid, rid


def with_profile(advisor="Mine", name="虚构学生", autonomy="偏低"):
    sid, rid = case(advisor, name, autonomy)
    prof = six_am.run_v06_for_report(rid)
    return sid, rid, prof["profile_id"]


# ---------------------------------------------------------------------------
# 1–2 · 数据总览页面（/dashboard 与 /insights/dashboard 别名）
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("who", ["admin", "mine", "summary", "viewer"])
@pytest.mark.parametrize("path", ["/dashboard", "/insights/dashboard"])
def test_dashboard_page_serves_shell(env, who, path):
    r = cli(env, who).get(path)
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert 'id="dashRoot"' in body
    assert "数据总览" in body
    assert "/api/dashboard/stats" in body
    assert "/api/dashboard/ai-analysis" in body


def test_dashboard_page_guards(env):
    r = anon(env).get("/dashboard")
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    assert cli(env, "front").get("/dashboard").status_code == 403


def test_dashboard_page_hides_admin_sections_for_non_admin(env):
    body = cli(env, "mine").get("/dashboard").get_data(as_text=True)
    assert "renderAdvisor(s) { return ''; }" in body
    assert "renderTimeline(s) { return ''; }" in body
    admin_body = cli(env, "admin").get("/dashboard").get_data(as_text=True)
    assert "renderAdvisor(s) { return ''; }" not in admin_body


# ---------------------------------------------------------------------------
# 3 · /api/dashboard/stats
# ---------------------------------------------------------------------------
def test_dashboard_stats_zero_data(env):
    body = cli(env, "admin").get("/api/dashboard/stats").get_json()
    assert body["ok"]
    stats = body["stats"]
    assert stats["headline"]["total_students"] == 0
    assert stats["headline"]["total_reports"] == 0
    assert stats["student_makeup"] == {"by_gender": [], "by_grade": [], "by_school": []}
    assert stats["student_profiles"] == []
    assert stats["timeline"] == []
    assert stats["indicator_trends"]["most_frequently_weak"] == []
    assert stats["cluster_patterns"]["clusters"] == []
    assert stats["dimension_balance"]["students"] == []
    assert stats["feedback_placeholder"]["available"] is False
    for dim in ("心力", "精力", "学习力", "生涯力"):
        assert stats["indicator_distributions"][dim]["evaluated"] == 0
        assert stats["dimension_correlations"]["matrix"][0][0] == 1.0


def test_dashboard_stats_admin_only_fields(env):
    sid, _rid = case()
    mk_report(sid, name="虚构学生", when=date(2026, 11, 2), path="g.pdf")

    admin = cli(env, "admin").get("/api/dashboard/stats").get_json()["stats"]
    assert admin["headline"]["total_reports"] == 2
    for key in ("advisor_performance", "advisor_name_review", "timeline"):
        assert key in admin
    assert "top_advisor" in admin["highlights"]
    assert admin["advisor_performance"][0]["advisor_name"] == "Mine"
    assert [row["month"] for row in admin["timeline"]] == ["2026-10", "2026-11"]

    for who in ("mine", "summary", "viewer"):
        stats = cli(env, who).get("/api/dashboard/stats").get_json()["stats"]
        for key in ("advisor_performance", "advisor_name_review", "timeline"):
            assert key not in stats, (who, key)
        assert "top_advisor" not in stats["highlights"]
        assert stats["headline"]["total_reports"] == 2  # 仍是全库聚合


def test_dashboard_stats_permissions(env):
    assert anon(env).get("/api/dashboard/stats").status_code == 401
    assert cli(env, "front").get("/api/dashboard/stats").status_code == 403


def test_dashboard_stats_ignores_advisor_scope(env):
    """F12-04 现状：总览接口不做顾问范围过滤，名下/非名下学生一律出现。"""
    mk_report(mk_student("甲学生", advisor="Mine"), name="甲学生", path="a.pdf")
    mk_report(mk_student("乙学生", advisor="Other"), name="乙学生", path="b.pdf")
    stats = cli(env, "mine").get("/api/dashboard/stats").get_json()["stats"]
    assert stats["headline"]["total_students"] == 2
    assert {p["student_name"] for p in stats["student_profiles"]} == {"甲学生", "乙学生"}


def test_dashboard_profile_cards_are_one_per_report(env):
    """F12-10 现状：06 学生侧写按报告取数，同一学生的复测会重复出现。"""
    sid = mk_student("复测学生")
    mk_report(sid, name="复测学生", when=date(2026, 10, 1), path="r1.pdf")
    mk_report(sid, name="复测学生", when=date(2026, 11, 1), path="r2.pdf")
    stats = cli(env, "admin").get("/api/dashboard/stats").get_json()["stats"]
    assert stats["headline"]["total_students"] == 1
    assert stats["headline"]["total_reports"] == 2
    assert [(p["student_name"], p["report_date"]) for p in stats["student_profiles"]] == [
        ("复测学生", "2026-10-01"), ("复测学生", "2026-11-01")]
    assert all(p["is_healthiest"] for p in stats["student_profiles"])


# ---------------------------------------------------------------------------
# 4 · /api/dashboard/ai-analysis（模型打桩）
# ---------------------------------------------------------------------------
def _stub_chat(monkeypatch, payload):
    calls = []

    def fake(messages, **kwargs):
        calls.append({"messages": messages, **kwargs})
        if isinstance(payload, Exception):
            raise payload
        return payload

    monkeypatch.setattr(insights_bp, "_dashscope_chat", fake)
    return calls


def test_ai_analysis_parses_json_block(env, monkeypatch):
    _stub_chat(monkeypatch, {
        "content": '```json\n{"dimension_summary": "四维整体", '
                   '"insights": [{"headline": "标题", "detail": "说明", "type": "distribution"}]}\n```',
        "tokens": 12, "time_ms": 3,
    })
    body = cli(env, "admin").get("/api/dashboard/ai-analysis").get_json()
    assert body["ok"]
    assert body["analysis"]["dimension_summary"] == "四维整体"
    assert body["analysis"]["insights"][0]["headline"] == "标题"
    assert body["stats"] == {"tokens": 12, "time_ms": 3, "model": "qwen-flash"}


def test_ai_analysis_zero_data_still_calls_model(env, monkeypatch):
    calls = _stub_chat(monkeypatch, {"content": "没有花括号的解读", "tokens": 1, "time_ms": 1})
    body = cli(env, "admin").get("/api/dashboard/ai-analysis").get_json()
    assert body["ok"]
    assert body["analysis"] == {"dimension_summary": "没有花括号的解读", "insights": []}
    prompt = calls[0]["messages"][1]["content"]
    assert "共 0 份报告, 0 名学生" in prompt
    assert "【学生对比】" not in prompt

    # 模型只回 "{}"：解析成空对象后原样返回，dashboard 显示「暂无洞察」且无小结
    _stub_chat(monkeypatch, {"content": "{}", "tokens": 1, "time_ms": 1})
    assert cli(env, "admin").get("/api/dashboard/ai-analysis").get_json()["analysis"] == {}


def test_ai_analysis_unparsable_and_failure(env, monkeypatch):
    _stub_chat(monkeypatch, {"content": "这是一段没有 JSON 的解读" * 30, "tokens": 5, "time_ms": 2})
    body = cli(env, "admin").get("/api/dashboard/ai-analysis").get_json()
    assert body["ok"] and body["analysis"]["insights"] == []
    assert len(body["analysis"]["dimension_summary"]) == 300

    # 花括号内不是合法 JSON：异常被外层捕获，返回 200 与 JSONDecodeError 文本
    _stub_chat(monkeypatch, {"content": "{不是 JSON}", "tokens": 1, "time_ms": 1})
    broken = cli(env, "admin").get("/api/dashboard/ai-analysis").get_json()
    assert broken["ok"] is False and broken["error"]

    _stub_chat(monkeypatch, RuntimeError("模型不可用"))
    r = cli(env, "admin").get("/api/dashboard/ai-analysis")
    assert r.status_code == 200
    assert r.get_json() == {"ok": False, "error": "模型不可用"}


def test_ai_analysis_permissions(env, monkeypatch):
    _stub_chat(monkeypatch, {"content": "{}", "tokens": 1, "time_ms": 1})
    assert cli(env, "viewer").get("/api/dashboard/ai-analysis").status_code == 200
    assert anon(env).get("/api/dashboard/ai-analysis").status_code == 401
    assert cli(env, "front").get("/api/dashboard/ai-analysis").status_code == 403


# ---------------------------------------------------------------------------
# 5–6 · 模型 JSON 与思维导图 Markdown
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("who", ["admin", "mine", "viewer"])
def test_model_json(env, who):
    body = cli(env, who).get("/api/six-am/model").get_json()
    assert body["ok"]
    assert body["model"]["version"] == "v0.6"
    assert [d["id"] for d in body["model"]["dims"]] == list(DIMS)
    assert body["model"]["levels"] == ["稳固", "关注", "风险", "阻塞"]


def test_model_markdown_and_permissions(env):
    r = cli(env, "viewer").get("/api/six-am/model.md")
    assert r.status_code == 200
    assert "text/markdown" in r.headers["Content-Type"]
    assert r.headers["Content-Disposition"] == "attachment; filename*=UTF-8''6am-mindmap-v0.6.md"
    assert r.get_data(as_text=True).startswith("# 6AM 思维导图")
    assert anon(env).get("/api/six-am/model.md").status_code == 401
    assert cli(env, "front").get("/api/six-am/model").status_code == 403


# ---------------------------------------------------------------------------
# 7–9 · 6AM 页面壳与退役规则页跳转
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("path", ["/six-am", "/insights/six-am"])
def test_six_am_page_shell(env, path):
    body = cli(env, "admin").get(path).get_data(as_text=True)
    assert 'id="sa2"' in body
    assert 'data-can-write="true"' in body
    assert 'data-is-admin="true"' in body
    assert 'data-can-review="true"' in body
    for name in ("common.js", "mindmap.js", "overview.js", "student.js", "rules.js"):
        assert "/js/six_am/%s?v=20261104" % name in body
    assert "/css/six_am.css?v=20261104" in body


def test_six_am_page_read_only_flags(env):
    viewer = cli(env, "viewer").get("/six-am").get_data(as_text=True)
    assert 'data-can-write="false"' in viewer and 'data-can-review="false"' in viewer
    summary = cli(env, "summary").get("/six-am").get_data(as_text=True)
    assert 'data-can-write="true"' in summary and 'data-can-review="false"' in summary


def test_six_am_page_guards(env):
    r = anon(env).get("/six-am")
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    assert cli(env, "front").get("/six-am").status_code == 403


def test_staff_rail_omits_six_am_entry(env):
    """F12-02 现状：桌面侧栏按固定五组投影，洞察组只保留数据总览与 Y4 研判。"""
    body = cli(env, "admin").get("/insights/six-am").get_data(as_text=True)
    nav = re.search(r'<nav class="side-nav">(.*?)</nav>', body, re.S).group(1)
    assert "/insights/dashboard" in nav and "/insights/y4-signals" in nav
    assert "/insights/six-am" not in nav
    rail = {g["key"]: [link["key"] for link in g["links"]]
            for g in app_utils.staff_rail_groups(app_utils.nav_for_role("admin"))}
    assert rail["insights"] == ["insights.dashboard", "insights.y4-signals"]


@pytest.mark.parametrize("path", ["/six-am/rules", "/insights/six-am/rules", "/insights/six-am/board"])
def test_rules_redirect(env, path):
    r = cli(env, "admin").get(path)
    assert r.status_code == 302
    assert r.headers["Location"].endswith("/insights/six-am?view=rules")
    r = anon(env).get(path)
    assert r.status_code == 302 and "/login" in r.headers["Location"]


# ---------------------------------------------------------------------------
# 10 · GET 档案
# ---------------------------------------------------------------------------
def test_profile_payload_contract(env):
    sid, rid = case()
    c = cli(env, "admin")
    r = c.get("/api/reports/%d/six-am" % rid)
    assert r.status_code == 404 and r.get_json() == {"ok": False, "error": "尚无 6AM 档案"}

    first = post(c, "/api/reports/%d/six-am/generate" % rid).get_json()
    body = c.get("/api/reports/%d/six-am" % rid).get_json()
    for key in ("profile_id", "version", "report_id", "report_date", "legacy", "profile", "versions"):
        assert key in body
    assert body["report_id"] == rid
    assert body["report_date"] == "2026-10-18"
    assert body["legacy"] is False
    assert body["profile"]["schema"] == "6am.v0.6"
    assert body["profile"]["student"]["name"] == "虚构学生"
    assert body["profile"]["dims"]["A1"]["level"] == "风险"
    assert body["version"] == first["version"] == 1
    assert body["versions"] == [{"profile_id": body["profile_id"], "version": 1,
                                 "created_at": body["versions"][0]["created_at"],
                                 "changes": ["Y4 初筛"]}]

    second = post(c, "/api/reports/%d/six-am/generate" % rid).get_json()
    old = c.get("/api/reports/%d/six-am?profile_id=%s" % (rid, first["profile_id"])).get_json()
    assert old["version"] == 1 and old["profile_id"] == first["profile_id"]
    latest = c.get("/api/reports/%d/six-am" % rid).get_json()
    assert latest["version"] == second["version"] == 2
    assert c.get("/api/reports/%d/six-am?profile_id=abc" % rid).status_code == 404


def test_profile_permissions(env):
    _sid, rid, _pid = with_profile()
    assert anon(env).get("/api/reports/%d/six-am" % rid).status_code == 401
    assert cli(env, "viewer").get("/api/reports/%d/six-am" % rid).status_code == 200
    assert cli(env, "summary").get("/api/reports/%d/six-am" % rid).status_code == 200
    assert cli(env, "other").get("/api/reports/%d/six-am" % rid).status_code == 403
    assert cli(env, "front").get("/api/reports/%d/six-am" % rid).status_code == 403


def test_profile_id_is_not_bound_to_the_report(env):
    """F12-01 现状：?profile_id= 不校验归属，可跨报告/跨学生取档案。"""
    _sid_a, rid_a, pid_a = with_profile("Mine", "甲学生")
    sid_b, rid_b, pid_b = with_profile("Other", "乙学生")
    c = cli(env, "mine")

    body = c.get("/api/reports/%d/six-am?profile_id=%s" % (rid_a, pid_b)).get_json()
    assert body["ok"] is True
    assert body["profile_id"] == pid_b
    assert body["report_id"] == rid_b
    assert body["profile"]["student"]["name"] == "乙学生"

    # JSON 导出走同一个选择器
    exported = c.get("/api/reports/%d/six-am/json?profile_id=%s" % (rid_a, pid_b)).get_json()
    assert exported["json"]["student"]["name"] == "乙学生"


# ---------------------------------------------------------------------------
# 11 · 生成
# ---------------------------------------------------------------------------
def test_generate_creates_and_bumps_versions(env):
    _sid, rid = case()
    c = cli(env, "admin")
    first = post(c, "/api/reports/%d/six-am/generate" % rid).get_json()
    assert first["ok"] and first["version"] == 1 and first["legacy"] is False
    second = post(c, "/api/reports/%d/six-am/generate" % rid).get_json()
    assert second["version"] == 2
    assert [row["version"] for row in second["versions"]] == [2, 1]
    assert post(c, "/api/reports/999999/six-am/generate").status_code == 404


def test_generate_legacy_profile_is_upgraded(env):
    sid, rid = case()
    legacy = {"schema": "six-am-profile-v3", "dimensions": {"A1": {"state": "At-Risk"}}}
    _db.add_six_am_profile(sid, rid, json.dumps(legacy, ensure_ascii=False), version=1)
    c = cli(env, "admin")
    old = c.get("/api/reports/%d/six-am" % rid).get_json()
    assert old["legacy"] is True
    new = post(c, "/api/reports/%d/six-am/generate" % rid).get_json()
    assert new["legacy"] is False and new["version"] == 2
    assert new["profile"]["dims"]["A1"]["level"] == "风险"


def test_generate_permissions(env):
    _sid, rid = case()
    assert cli(env, "viewer").post("/api/reports/%d/six-am/generate" % rid).status_code == 403
    assert cli(env, "other").post("/api/reports/%d/six-am/generate" % rid).status_code == 403
    assert anon(env).post("/api/reports/%d/six-am/generate" % rid).status_code == 401
    # 概要账号可以重跑（仅有评议被 can_see_full 拦下）
    assert post(cli(env, "summary"), "/api/reports/%d/six-am/generate" % rid).status_code == 200


# ---------------------------------------------------------------------------
# 12 · 输入（会谈 / FT / 家长）与版本递增
# ---------------------------------------------------------------------------
def test_inputs_merge_and_state_changes(env):
    _sid, rid, _pid = with_profile()
    c = cli(env, "admin")

    confirmed = post(c, "/api/reports/%d/six-am/inputs" % rid,
                     {"talks": {"A1": {"result": "confirm", "note": "会谈确认"}}})
    assert confirmed.status_code == 200
    body = confirmed.get_json()
    assert body["version"] == 2
    a1 = body["profile"]["dims"]["A1"]
    assert a1["level"] == "阻塞" and a1["blocked"] is True
    assert body["profile"]["inputs"]["talks"]["A1"]["at"] == date.today().isoformat()

    adjusted = post(c, "/api/reports/%d/six-am/inputs" % rid,
                    {"talks": {"A1": {"result": "set", "set_level": "关注"}}})
    a1 = adjusted.get_json()["profile"]["dims"]["A1"]
    assert a1["level"] == "关注" and a1["model_level"] == "风险" and a1["set_by_talk"] is True

    ft = post(c, "/api/reports/%d/six-am/inputs" % rid,
              {"ft": {"goal": {"judgement": "不认同"}},
               "parent": {"complaint": {"text": "家长主诉"}}})
    inputs = ft.get_json()["profile"]["inputs"]
    assert inputs["ft"]["goal"]["judgement"] == "不认同"
    assert inputs["parent"]["complaint"]["text"] == "家长主诉"
    assert inputs["talks"]["A1"]["result"] == "set"  # 未提及的维度保留

    cleared = post(c, "/api/reports/%d/six-am/inputs" % rid, {"talks": {"A1": None}})
    assert "A1" not in cleared.get_json()["profile"]["inputs"]["talks"]


@pytest.mark.parametrize("body,fragment", [
    ({"talks": {"A6": {"result": "confirm"}}}, "A1–A5"),
    ({"talks": {"A1": {"result": "maybe"}}}, "confirm、deny 或 set"),
    ({"talks": {"A1": {"result": "set"}}}, "必须给出有效级别"),
    ({"talks": {"A1": {"result": "set", "set_level": "很好"}}}, "必须给出有效级别"),
    ({"talks": {"A1": {"result": "confirm", "causes": ["nope"]}}}, "归因无效"),
    ({"talks": {"A1": {"result": "confirm", "note": "x" * 501}}}, "500"),
    ({"ft": "x"}, "必须是对象"),
])
def test_inputs_reject_bad_payload_without_writing(env, body, fragment):
    _sid, rid, pid = with_profile()
    before = _db.get_six_am_profile(pid)["profile_json"]
    r = post(cli(env, "admin"), "/api/reports/%d/six-am/inputs" % rid, body)
    assert r.status_code == 400
    assert fragment in r.get_json()["error"]
    assert _db.get_six_am_profile(pid)["profile_json"] == before


def test_inputs_permissions(env):
    _sid, rid, _pid = with_profile()
    talk = {"talks": {"A1": {"result": "confirm"}}}
    assert post(cli(env, "viewer"), "/api/reports/%d/six-am/inputs" % rid, talk).status_code == 403
    assert post(cli(env, "other"), "/api/reports/%d/six-am/inputs" % rid, talk).status_code == 403
    assert post(anon(env), "/api/reports/%d/six-am/inputs" % rid, talk).status_code == 401
    # 概要账号也能写入会谈记录（F12-05）
    assert post(cli(env, "summary"), "/api/reports/%d/six-am/inputs" % rid, talk).status_code == 200


# ---------------------------------------------------------------------------
# 13 · JSON 导出
# ---------------------------------------------------------------------------
def test_json_export_matches_profile(env):
    _sid, rid, _pid = with_profile()
    c = cli(env, "admin")
    payload = c.get("/api/reports/%d/six-am" % rid).get_json()
    body = c.get("/api/reports/%d/six-am/json" % rid).get_json()
    assert body["ok"]
    assert body["filename"] == "6AM数据_虚构学生.json"
    exported = body["json"]
    assert exported["schema"] == "6am.v0.6"
    assert exported["export_schema"] == "six-am-json-v1"
    for dim in DIMS:
        assert exported["dims"][dim]["level"] == payload["profile"]["dims"][dim]["level"]
    # v0.6 档案里没有 legacy 的 dimensions/questions/support_plan，锚点字段不会补出（F12-07）
    assert "dimensions" not in exported
    assert all("basis_rules" not in exported["dims"][dim] for dim in DIMS)


def test_json_export_before_generate_and_permissions(env):
    _sid, rid = case()
    assert cli(env, "admin").get("/api/reports/%d/six-am/json" % rid).status_code == 404
    _sid, rid, _pid = with_profile()
    assert cli(env, "viewer").get("/api/reports/%d/six-am/json" % rid).status_code == 200
    assert cli(env, "other").get("/api/reports/%d/six-am/json" % rid).status_code == 403
    assert anon(env).get("/api/reports/%d/six-am/json" % rid).status_code == 401


# ---------------------------------------------------------------------------
# 14–15 · 团队评议
# ---------------------------------------------------------------------------
def test_reviews_get_contract(env):
    sid, rid = case()
    c = cli(env, "mine")
    empty = c.get("/api/reports/%d/six-am/reviews" % rid).get_json()
    assert empty == {"ok": True, "profile_id": None, "version": None, "reviews": {}}

    prof = six_am.run_v06_for_report(rid)
    body = c.get("/api/reports/%d/six-am/reviews" % rid).get_json()
    assert body["profile_id"] == prof["profile_id"] and body["version"] == prof["version"]
    assert body["reviews"] == {}
    assert c.get("/api/reports/999999/six-am/reviews").status_code == 404
    assert cli(env, "other").get("/api/reports/%d/six-am/reviews" % rid).status_code == 403


def test_profile_versions_timeline_ignores_v06_levels(env):
    """F12-08 现状：versions[].changes 只比 legacy dimensions.state，v0.6 变化一律「重跑，无变化」。"""
    _sid, rid, _pid = with_profile()
    c = cli(env, "admin")
    post(c, "/api/reports/%d/six-am/inputs" % rid,
         {"talks": {"A2": {"result": "set", "set_level": "关注"}}})
    body = c.get("/api/reports/%d/six-am" % rid).get_json()
    assert body["profile"]["dims"]["A2"]["level"] == "关注"
    assert body["versions"][0]["changes"] == ["重跑，无变化"]
    assert body["versions"][-1]["changes"] == ["Y4 初筛"]


def test_reviews_post_and_latest_wins(env):
    _sid, rid, pid = with_profile()
    c = cli(env, "admin")
    body = {"profile_id": pid, "dim": "A1", "verdict": "agree", "note": "同意",
            "owner": "王老师", "due_date": "2026-11-30"}
    first = post(c, "/api/reports/%d/six-am/reviews" % rid, body)
    assert first.status_code == 200
    rev = first.get_json()["review"]
    assert (rev["verdict"], rev["adjusted_state"], rev["note"], rev["owner"], rev["due_date"]) == (
        "agree", None, "同意", "王老师", "2026-11-30")
    assert rev["author"] == "管理员甲"

    n_profiles = len(_db.get_six_am_profiles_by_student(_sid))
    post(c, "/api/reports/%d/six-am/reviews" % rid,
         dict(body, verdict="adjust", adjusted_state="关注"))
    latest = c.get("/api/reports/%d/six-am/reviews" % rid).get_json()["reviews"]["A1"]
    assert latest["verdict"] == "adjust" and latest["adjusted_state"] == "关注"
    assert len(_db.get_six_am_profiles_by_student(_sid)) == n_profiles  # 只追加，不新增版本


def test_regenerate_orphans_team_reviews(env):
    """F12-03 现状：重新生成后评议挂旧档案，新档案的 /reviews 立即变空。"""
    _sid, rid, pid = with_profile()
    c = cli(env, "admin")
    post(c, "/api/reports/%d/six-am/reviews" % rid,
         {"profile_id": pid, "dim": "A1", "verdict": "adjust", "adjusted_state": "关注"})
    assert c.get("/api/reports/%d/six-am/reviews" % rid).get_json()["reviews"]["A1"]["verdict"] == "adjust"

    new = post(c, "/api/reports/%d/six-am/generate" % rid).get_json()
    body = c.get("/api/reports/%d/six-am/reviews" % rid).get_json()
    assert body["profile_id"] == new["profile_id"] != pid
    assert body["reviews"] == {}
    assert _db.latest_six_am_reviews(pid)["A1"]["verdict"] == "adjust"  # 数据还在，只是不再展示


@pytest.mark.parametrize("override,fragment", [
    ({"profile_id": None}, "缺少有效的档案 ID"),
    ({"dim": "A6"}, "A1–A5"),
    ({"verdict": "maybe"}, "agree、adjust 或 evidence"),
    ({"verdict": "adjust"}, "必须给出有效状态"),
    ({"verdict": "adjust", "adjusted_state": "At-Risk"}, "必须给出有效状态"),
    ({"note": "字" * 501}, "500"),
    ({"owner": "字" * 51}, "50"),
    ({"due_date": "2026/11/04"}, "YYYY-MM-DD"),
])
def test_reviews_reject_bad_input(env, override, fragment):
    _sid, rid, pid = with_profile()
    body = {"profile_id": pid, "dim": "A1", "verdict": "agree"}
    body.update(override)
    r = post(cli(env, "admin"), "/api/reports/%d/six-am/reviews" % rid, body)
    assert r.status_code == 400 and fragment in r.get_json()["error"]
    assert _db.latest_six_am_reviews(pid) == {}


def test_reviews_profile_must_belong_to_report(env):
    _sid, rid, _pid = with_profile()
    other_rid = mk_report(_sid, path="other.pdf")
    other_pid = six_am.run_v06_for_report(other_rid)["profile_id"]
    r = post(cli(env, "admin"), "/api/reports/%d/six-am/reviews" % rid,
             {"profile_id": other_pid, "dim": "A1", "verdict": "agree"})
    assert r.status_code == 400 and r.get_json()["error"] == "档案不属于该报告"


@pytest.mark.parametrize("who,status", [("admin", 200), ("mine", 200), ("summary", 403),
                                        ("viewer", 403), ("other", 403)])
def test_reviews_permissions(env, who, status):
    _sid, rid, pid = with_profile()
    r = post(cli(env, who), "/api/reports/%d/six-am/reviews" % rid,
             {"profile_id": pid, "dim": "A1", "verdict": "agree"})
    assert r.status_code == status
    if status != 200:
        assert _db.latest_six_am_reviews(pid) == {}
    # 读：概要账号可读
    if who == "summary":
        assert cli(env, who).get("/api/reports/%d/six-am/reviews" % rid).status_code == 200


# ---------------------------------------------------------------------------
# 16 · 概览
# ---------------------------------------------------------------------------
def test_cohort_counts_and_pending(env):
    sid_a, rid_a, _pid_a = with_profile("Mine", "甲学生")
    sid_b, rid_b = case("Mine", "乙学生")
    only_student = mk_student("丙学生", advisor="Mine")
    other_sid, other_rid, _opid = with_profile("Other", "丁学生")

    body = cli(env, "admin").get("/api/six-am/cohort").get_json()
    assert body["ok"] and body["model_version"] == "v0.6"
    rows = {row["student_id"]: row for row in body["students"]}
    assert rows[sid_a]["pending"] is False
    assert rows[sid_a]["levels"]["A1"] == "风险"
    assert rows[sid_a]["needs_talk"] == ["A1"]
    assert rows[sid_b]["pending"] is True
    assert rows[sid_b]["levels"] == {dim: None for dim in DIMS}
    assert only_student not in rows  # 无报告的学生不列出
    assert body["no_report"] == 1
    assert body["pending"] == 1
    assert rows[other_sid]["pending"] is False


def test_cohort_scope_and_zero_data(env):
    empty = cli(env, "admin").get("/api/six-am/cohort").get_json()
    assert empty["students"] == [] and empty["no_report"] == 0 and empty["pending"] == 0

    mine_sid, _r1 = case("Mine", "甲学生")
    other_sid, _r2 = case("Other", "乙学生")

    mine = cli(env, "mine").get("/api/six-am/cohort").get_json()
    assert [row["student_id"] for row in mine["students"]] == [mine_sid]
    viewer = cli(env, "viewer").get("/api/six-am/cohort").get_json()
    assert {row["student_id"] for row in viewer["students"]} == {mine_sid, other_sid}
    assert anon(env).get("/api/six-am/cohort").status_code == 401
    assert cli(env, "front").get("/api/six-am/cohort").status_code == 403


def test_cohort_uses_latest_report(env):
    sid, rid = case()
    six_am.run_v06_for_report(rid)
    newer = mk_report(sid, name="虚构学生", when=date(2026, 12, 3), path="newer.pdf")
    row = {r["student_id"]: r for r in cli(env, "admin").get("/api/six-am/cohort").get_json()["students"]}[sid]
    assert row["report_id"] == newer and row["pending"] is True


# ---------------------------------------------------------------------------
# 17 · 全量重算
# ---------------------------------------------------------------------------
def test_rerun_all_generates_missing_profiles(env):
    sid_a, rid_a = case("Mine", "甲学生")
    sid_b, rid_b = case("Other", "乙学生")
    body = post(cli(env, "admin"), "/api/six-am/rerun-all").get_json()
    assert body["ok"] and body["failed"] == []
    assert body["count"] == 2
    assert len(_db.get_six_am_profiles_by_student(sid_a)) == 1
    assert len(_db.get_six_am_profiles_by_student(sid_b)) == 1

    again = post(cli(env, "admin"), "/api/six-am/rerun-all").get_json()
    assert again["count"] == 2
    assert len(_db.get_six_am_profiles_by_student(sid_a)) == 2


def test_rerun_all_permissions(env):
    case()
    assert post(cli(env, "viewer"), "/api/six-am/rerun-all").status_code == 403
    assert post(cli(env, "mine"), "/api/six-am/rerun-all").status_code == 403
    assert post(anon(env), "/api/six-am/rerun-all").status_code == 401


def test_rerun_all_reports_failures(env):
    sid, rid = case()
    with _db.Session(_db.engine) as sess:
        sess.execute(_db.Report.__table__.update().where(_db.Report.id == rid)
                     .values(data_json="not-json"))
        sess.commit()
    body = post(cli(env, "admin"), "/api/six-am/rerun-all").get_json()
    assert body["ok"] and body["count"] == 0 and body["failed"] == [rid]
    assert _db.get_six_am_profiles_by_student(sid) == []


# ---------------------------------------------------------------------------
# 18 · Y4 研判页
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("path", ["/y4-signals", "/insights/y4-signals"])
def test_y4_signals_page(env, path):
    r = cli(env, "admin").get(path)
    assert r.status_code == 200
    body = r.get_data(as_text=True)
    assert "Y4 研判" in body
    assert "/api/students" in body
    assert "/y4-signals" in body
    assert anon(env).get(path).status_code == 302
    assert cli(env, "front").get(path).status_code == 403


# ---------------------------------------------------------------------------
# 方法矩阵
# ---------------------------------------------------------------------------
def test_method_matrix(env):
    _sid, rid, pid = with_profile()
    c = cli(env, "admin")
    for path in ("/api/six-am/model", "/api/six-am/cohort", "/api/dashboard/stats",
                 "/api/reports/%d/six-am" % rid, "/api/reports/%d/six-am/json" % rid,
                 "/api/reports/%d/six-am/reviews" % rid):
        head = c.head(path)
        assert head.status_code == 200 and head.get_data() == b"", path
        options = c.options(path)
        assert options.status_code == 200
        assert "GET" in options.headers.get("Allow", ""), path
        assert c.put(path).status_code == 405, path
    # reviews 同一路径同时挂 GET 与 POST：READ 之外的 DELETE/PUT 才是 405
    assert c.get("/api/reports/%d/six-am/reviews" % rid).status_code == 200
    assert c.put("/api/reports/%d/six-am/reviews" % rid).status_code == 405
    inputs = c.options("/api/reports/%d/six-am/inputs" % rid)
    assert inputs.status_code == 200 and "POST" in inputs.headers["Allow"]
    assert c.get("/api/reports/%d/six-am/inputs" % rid).status_code == 405
    rerun = c.options("/api/six-am/rerun-all")
    assert rerun.status_code == 200 and "POST" in rerun.headers["Allow"]
    assert c.get("/api/six-am/rerun-all").status_code == 405
