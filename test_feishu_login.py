"""Feishu's network boundary is faked. Use real Flask sessions and a disposable database."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

import pytest
import db
import feishu_login as sso
from test_institute import site, login


_transport_post = sso.api._post


@pytest.fixture()
def org(monkeypatch, site):
    for key in sso.LOGIN_KEYS:
        monkeypatch.delenv(key, raising=False)
    for key, value in {
        "APP_ID": "cli_demo", "APP_SECRET": "demo-secret",
        "LOGIN_TENANT_KEY": "tenant", "LOGIN_CHAT_ID": "oc_test",
        "LOGIN_REDIRECT_URI": "https://staff.example.org/auth/feishu/callback",
        "API_BASE": "https://open.feishu.cn",
    }.items():
        monkeypatch.setenv("FEISHU_" + key, value)
    monkeypatch.setattr(sso, "_cache", {})
    profile = {"open_id": "ou_teacher", "tenant_key": "tenant", "name": "林老师"}
    group = {"ou_teacher"}
    def post(path, data, *, base_url):
        assert base_url == "https://open.feishu.cn"
        if path == "/open-apis/auth/v3/tenant_access_token/internal":
            assert data == {"app_id":"cli_demo", "app_secret":"demo-secret"}
            return {"code":0, "tenant_access_token":"tenant-token"}
        assert data["client_secret"] == "demo-secret"
        assert path == "/open-apis/authen/v2/oauth/token"
        assert data["client_id"] == "cli_demo" and data["code"] == "ok"
        assert data["code_verifier"] and data["redirect_uri"] == sso.config().redirect
        return {"code": 0, "access_token": "user-token"}
    def get(path, token):
        if path == "authen/v1/user_info":
            assert token == "user-token"
            return profile
        assert token == "tenant-token" and path.startswith("im/v1/chats/oc_test/members?")
        if "page_token=next" not in path:
            return {"items": [{"member_id": "ou_other"}], "has_more": True, "page_token": "next"}
        return {"items": [{"member_id": oid, "member_id_type": "open_id"} for oid in group], "has_more": False}
    monkeypatch.setattr(sso.api, "_post", post)
    monkeypatch.setattr(sso, "_token_cache", {})
    monkeypatch.setattr(sso, "_get", get)
    return profile, group


def begin(c, link=None):
    if link:
        c.get("/login?mode=link")
        with c.session_transaction() as data:
            csrf = data["_csrf_token"]
        r = c.post("/auth/feishu", data={"username":link, "password":"test", "csrf":csrf})
    else:
        r = c.get("/auth/feishu")
    assert r.status_code == 303 and r.headers["Cache-Control"] == "no-store"
    loc = urlsplit(r.location)
    assert loc.hostname == "accounts.feishu.cn"
    args = parse_qs(loc.query)
    assert args["code_challenge_method"] == ["S256"] and "client_secret" not in args
    assert args["redirect_uri"] == [sso.config().redirect]
    return {"code":"ok", "state":args["state"][0]}


def complete(c, link=None):
    r = c.get("/auth/feishu/callback",query_string=begin(c, link))
    assert r.headers["Referrer-Policy"] == "no-referrer"
    return r.location


CONFIRM = "/auth/feishu/confirm"


def pending(c):
    assert complete(c) == CONFIRM
    page = c.get(CONFIRM)
    assert page.status_code == 200 and page.headers["Cache-Control"] == "no-store"
    assert "绑定已有账号" in page.text and "确认开通 L1" in page.text
    assert "ou_teacher" not in page.text and "user-token" not in page.text
    with c.session_transaction() as data:
        assert "_feishu_flow" not in data and "user_id" not in data and "ou_teacher" not in str(data)
        return {"ticket": data["_feishu_enrollment"], "csrf": data["_csrf_token"]}


def test_unconfigured(site, monkeypatch):
    monkeypatch.delenv("FEISHU_LOGIN_CHAT_ID", raising=False)
    c=site.test_client()
    assert "使用飞书登录" not in c.get("/login").text
    assert c.get("/auth/feishu").location.endswith("unavailable")
    login(site,"owner")


def test_login_choices(site, org):
    c = site.test_client()
    page = c.get("/login?next=/app/institute").text
    primary, options = page.split('<details id="other"', 1)
    assert "使用飞书登录" in primary and "使用账号密码登录" not in primary
    assert options.lstrip().startswith(">")
    summary, links = options.split("</summary>", 1)
    assert "其他登录方式" in summary and "已有排班或管理权限" in summary
    assert "首次使用请先绑定已有账号" in summary
    for mode in ("link", "password"):
        assert f"mode={mode}&amp;next=/app/institute" in links
        form = c.get(f"/login?mode={mode}&next=/app/institute").text
        assert '/login?next=/app/institute#other' in form


def test_member_and_admin_roles(site, org):
    c=site.test_client()
    page=c.get("/login").text
    assert "使用飞书登录" in page and "绑定已有账号" in page and "demo-secret" not in page
    assert c.post(CONFIRM, data=pending(c)).location == "/app/handbook"
    assert c.get("/api/app/boot").json["user"]["feishu_only"]
    assert c.get("/api/users").status_code==403
    assert c.get("/api/institute/calendar").status_code==403
    with c.session_transaction() as data:
        assert "user-token" not in str(data) and "_feishu_flow" not in data
        uid=data["user_id"]
    user=db.get_user_by_id(uid)
    assert user["role"]=="L1" and user["display_name"]=="林老师" and user["student_scope"]=="none"
    assert user["feishu_login"] and not user["feishu_open_id"]
    assert not db.verify_user(user["username"], "!")
    admin=login(site,"owner")
    path=f"/api/users/{uid}"
    assert admin.put(path,json={"password":"test"}).status_code==400
    assert admin.delete(path).status_code==400
    for level,dest,role in [("L2","/app/calendar","L2"),("L3","/platforms","admin"),("L1","/app/handbook","L1")]:
        r=admin.put(path,json={"role":level})
        assert r.status_code==200, r.json
        assert c.get("/login").location == dest
        c.get("/logout")
        assert complete(c)==dest
        assert c.get("/api/app/boot").json["user"]["role"]==role
        assert (c.get("/api/users").status_code==200)==(role=="admin")
    assert admin.put(path,json={"is_active":False}).status_code==200
    assert c.get("/api/app/boot").status_code==401
    assert complete(c).endswith("inactive")
    assert len(db.list_users())==2


def test_link_existing_admin_needs_password(site,org):
    c=site.test_client()
    owner=db.get_user_by_username("owner")
    db.update_user(owner["id"],feishu_open_id="ou_teacher")
    assert complete(c).endswith("link")
    assert c.post("/auth/feishu",data={"username":"owner","password":"test"}).location.endswith("invalid")
    assert complete(c,"owner")=="/platforms"
    assert c.get("/api/admin/check").json["user_id"]==owner["id"]
    db.update_user(owner["id"],feishu_open_id="ou_new")
    c.get("/logout")
    assert complete(c)=="/platforms"
    assert db.verify_user("owner","test")
    org[0]["open_id"]="ou_other"
    assert complete(site.test_client(),"owner").endswith("conflict")
    assert len(db.list_users())==1


def test_denied_and_replay(site,org,monkeypatch):
    c=site.test_client()
    q=begin(c)
    cb="/auth/feishu/callback"
    assert c.get(cb,query_string={**q,"state":"bad"}).location.endswith("invalid")
    assert c.get(cb,query_string=q).location.endswith("invalid")
    q=begin(c)
    with c.session_transaction() as data:
        data["_feishu_flow"]={**data["_feishu_flow"],"ts":1}
    assert c.get(cb,query_string=q).location.endswith("invalid")
    org[0]["tenant_key"]="invalid"
    assert complete(c).endswith("tenant")
    org[0]["tenant_key"]="tenant"
    org[1].clear()
    assert complete(c).endswith("group")
    monkeypatch.setattr(sso,"fetch_members",lambda cfg: (_ for _ in ()).throw(TimeoutError()))
    assert complete(c).endswith("unavailable")
    assert len(db.list_users())==1 and not c.get("/api/admin/check").json["authenticated"]


def test_group_exit(site,org):
    c=site.test_client()
    assert c.post(CONFIRM, data=pending(c)).location == "/app/handbook"
    org[1].clear()
    sso._cache.clear()
    assert c.get("/api/institute/calendar").status_code==401
    assert complete(c).endswith("group")
    assert len(db.list_users())==2


def test_concurrent_enrollment(site, org):
    c = site.test_client()
    form = pending(c)
    cookie = c.get_cookie("session").value

    def attempt(_):
        client = site.test_client()
        client.set_cookie("session", cookie)
        return client.post(CONFIRM, data=form).location

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, range(2)))
    assert sorted(results) == ["/app/handbook", "/login?feishu=invalid"]
    assert len(db.list_users()) == 2
    assert attempt(3).endswith("invalid")


def test_confirm_requires_explicit_fresh_choice(site, org):
    c = site.test_client()
    form = pending(c)
    assert len(db.list_users()) == 1
    assert site.test_client().post(CONFIRM, data=form).location.endswith("invalid")
    for field in form:
        assert c.post(CONFIRM, data={**form, field: "bad"}).location.endswith("invalid")
    assert len(db.list_users()) == 1
    with db.Session(db.engine) as sess:
        sess.query(db.FeishuEnrollment).update({"expires_at": datetime(2000, 1, 1)})
        sess.commit()
    assert c.post(CONFIRM, data=form).location.endswith("invalid")
    assert len(db.list_users()) == 1


def test_existing_without_notifications_can_switch_to_binding(site, org):
    owner = db.get_user_by_username("owner")
    db.update_user(owner["id"], display_name=org[0]["name"])
    c = site.test_client()
    form = pending(c)
    cookie = c.get_cookie("session").value
    assert complete(c, "owner") == "/platforms"
    assert c.get("/api/admin/check").json["user_id"] == owner["id"]
    assert c.get("/app/institute").status_code == 200
    assert complete(site.test_client()) == "/platforms"
    old = site.test_client()
    old.set_cookie("session", cookie)
    assert old.post(CONFIRM, data=form).location.endswith("invalid")
    assert len(db.list_users()) == 1


@pytest.mark.parametrize("case", ["group", "unavailable", "link", "conflict", "invalid"])
def test_changes_before_confirmation(site, org, monkeypatch, case):
    c = site.test_client()
    form = pending(c)
    if case == "group":
        org[1].clear()
    elif case == "unavailable":
        monkeypatch.setattr(sso, "fetch_members", lambda cfg: (_ for _ in ()).throw(TimeoutError()))
    elif case == "link":
        db.update_user(db.get_user_by_username("owner")["id"], feishu_open_id=org[0]["open_id"])
    elif case == "conflict":
        assert complete(site.test_client(), "owner") == "/platforms"
    else:
        monkeypatch.setenv("FEISHU_LOGIN_TENANT_KEY", "changed")
    assert c.post(CONFIRM, data=form).location.endswith(case)
    assert c.post(CONFIRM, data=form).location.endswith("invalid")
    assert not c.get("/api/admin/check").json["authenticated"]
    assert len(db.list_users()) == 1


def test_cancel_retry_and_wrong_credentials(site, org):
    c = site.test_client()
    query = begin(c, "owner")
    query.pop("code")
    r = c.get("/auth/feishu/callback", query_string={**query, "error": "access_denied"})
    assert r.location.endswith("cancelled")
    page = c.get(r.location)
    assert "验证并前往飞书" in page.text and "授权已取消" in page.text
    with c.session_transaction() as data:
        csrf = data["_csrf_token"]
    from blueprints.auth import LOGIN_RATE_LIMIT
    for _ in range(LOGIN_RATE_LIMIT):
        assert c.post("/auth/feishu", data=dict(username="owner", password="bad", csrf=csrf)).location.endswith("credentials")
    assert c.post("/auth/feishu", data=dict(username="owner", password="test", csrf=csrf)).location.endswith("limited")
    assert len(db.list_users()) == 1 and not db.get_user_by_username("owner")["feishu_login"]


@pytest.mark.parametrize("legacy", [False, True])
def test_binding_preserves_calendar_and_training(site, org, legacy):
    from test_y4_oral import upload, MATERIAL, URL
    from test_institute import plan, slot
    import y4_oral
    uid = db.create_user("trainee", "test", "L1")
    old = login(site, "trainee", trained=True)
    office = db.get_default_location_id()
    calendar = "/api/institute/calendar"
    assert old.put(calendar, json=plan(office, slot())).status_code == 200
    booking = db.add_booking("Demo", datetime.fromisoformat(slot().replace("|", "T")), location_id=office)
    db.assign_booking_assessor(booking, uid)
    before = old.get(calendar).json
    assert before["meetings"]
    assert old.put(URL + "/progress", json=dict(step="faq-abcde123", done=True)).status_code == 200
    aid = upload(old).json["id"]
    if legacy:
        # Simulate an existing teacher whose work predates the new onboarding table.
        from staff_learning import LearningAccess
        with db.Session(db.engine) as sess:
            sess.delete(sess.get(LearningAccess, uid))
            sess.commit()
    c = site.test_client()
    destination = complete(c, "trainee")
    if legacy:
        from test_staff_learning import read, API
        assert destination == "/app/handbook"
        assert c.get(calendar).status_code == old.get(calendar).status_code == 403
        assert not c.get(MATERIAL).json["oral"]
        read(old, "faq")
        assert old.post(API, json={"action":"handbook"}).status_code == 200
        assert c.get(calendar).json == before
        assert old.post(API, json={"action":"enroll"}).status_code == 200
        read(old, "reference")
        assert old.post(API, json={"action":"quiz"}).status_code == 200
        assert c.get(MATERIAL).json["exam"]["states"]["A04"]
    else:
        assert destination == "/app/calendar"
    with c.session_transaction() as data:
        assert data["user_id"] == uid
    assert c.get(calendar).json == before
    for page in ("handbook", "journey"):
        assert c.get("/app/" + page).status_code == 200
    assert "faq-abcde123" in c.get(MATERIAL).json["exam"]["marks"]
    with db.Session(db.engine) as sess:
        answer = sess.get(y4_oral.Answer, aid)
        assert answer.uid == uid and answer.audio
    assert db.get_user_by_id(uid)["role"] == "L1" and len(db.list_users()) == 2


def test_logged_in_owner_cannot_inadvertently_enroll(site, org):
    c = login(site, "owner")
    assert complete(c).endswith("signed_in")
    assert c.get(CONFIRM).location.endswith("invalid")
    assert len(db.list_users()) == 1


def test_password_change_during_binding(site, org):
    c = site.test_client()
    query = begin(c, "owner")
    db.update_user(db.get_user_by_username("owner")["id"], password="changed")
    assert c.get("/auth/feishu/callback", query_string=query).location.endswith("conflict")
    assert not db.get_user_by_username("owner")["feishu_login"]


@pytest.mark.parametrize(("code", "reason"), [
    (20003, "invalid"), (20004, "invalid"), (20065, "invalid"),
    (20010, "scope"), (20066, "account"), (20050, "unavailable"),
])
def test_oauth_error_mapping(site, org, monkeypatch, code, reason):
    def fail(*args, **kwargs):
        raise sso.api.FeishuError("private detail", code=code)
    monkeypatch.setattr(sso.api, "_post", fail)
    c = site.test_client()
    location = complete(c)
    assert location == "/login?feishu=" + reason
    assert "private detail" not in c.get(location).text
    assert len(db.list_users()) == 1


def test_concurrent_first_logins_one_account(site, org):
    clients = [site.test_client(), site.test_client()]
    forms = [pending(c) for c in clients]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda i: clients[i].post(CONFIRM, data=forms[i]).location, range(2)))
    assert sorted(results) == ["/app/handbook", "/login?feishu=conflict"]
    assert len(db.list_users()) == 2


def test_provider_http_error_without_disclosing_body(site, org, monkeypatch):
    import io
    import urllib.error
    import urllib.request
    # Exercise the shared transport's real HTTP error handling.
    monkeypatch.setattr(sso.api, "_post", _transport_post)

    def expired(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 400, "invalid", {},
                                     io.BytesIO(b'{"code":20004,"error_description":"private detail"}'))

    monkeypatch.setattr(urllib.request, "urlopen", expired)
    c = site.test_client()
    assert complete(c) == "/login?feishu=invalid"
    assert len(db.list_users()) == 1


def test_unauthenticated_booking_does_not_call_feishu(site, org, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Public booking accessed the staff membership service")
    monkeypatch.setattr(sso, "fetch_members", unexpected)
    client = site.test_client()
    assert client.get("/booking").status_code == 200
    offices = client.get("/api/locations?bookable=1").json["locations"]
    assert offices and all(set(office) == {"id", "name", "can_book"} for office in offices)
    assert client.get("/api/institute/team").status_code == 401


def test_group_exit_does_not_revoke_password(site, org):
    c = site.test_client()
    assert complete(c, "owner") == "/platforms"
    org[1].clear()
    sso._cache.clear()
    assert c.get("/api/app/boot").status_code == 401
    assert complete(c).endswith("group")
    assert login(site, "owner").get("/app/institute").status_code == 200


def test_distinct_new_teachers_same_name_return_to_own_accounts(site, org):
    profile, group = org
    owner = db.get_user_by_username("owner")
    db.update_user(owner["id"], display_name=profile["name"])
    users = {}
    for oid in ("ou_teacher", "ou_second"):
        profile["open_id"] = oid
        group.add(oid)
        client = site.test_client()
        form = pending(client)
        assert len(db.list_users()) == 1 + len(users)
        assert client.post(CONFIRM, data=form).location == "/app/handbook"
        with client.session_transaction() as session:
            uid = session["user_id"]
        assert uid != owner["id"] and uid not in users.values()
        users[oid] = uid
        assert db.get_user_by_id(uid)["role"] == "L1"
        assert client.get("/api/users").status_code == 403
        assert client.get("/api/institute/calendar").status_code == 403
        client.get("/logout")
    for oid, uid in users.items():
        profile["open_id"] = oid
        client = site.test_client()
        assert complete(client) == "/app/handbook"
        with client.session_transaction() as session:
            assert session["user_id"] == uid
    assert len(db.list_users()) == 3 and not db.get_user_by_id(owner["id"])["feishu_login"]


def test_separate_apps_login_binding_and_notification_token(site, org, monkeypatch):
    import io
    import json
    import urllib.request
    from scripts.check_feishu_login import main as check_login
    monkeypatch.setenv("FEISHU_LOGIN_APP_ID", "cli_login")
    monkeypatch.setenv("FEISHU_LOGIN_APP_SECRET", "login-key")
    monkeypatch.setenv("FEISHU_API_BASE", "https://notifications.invalid")
    monkeypatch.setenv("SECRET_KEY", "test")
    monkeypatch.setattr(sso.api, "_token_cache", {"token":"", "expires_at":0})
    monkeypatch.setattr(sso.api, "_post", _transport_post)
    calls = []

    def transport(request, timeout):
        data = json.loads(request.data)
        url = urlsplit(request.full_url)
        if url.path == "/open-apis/auth/v3/tenant_access_token/internal":
            if url.hostname == "notifications.invalid":
                assert data == {"app_id":"cli_demo", "app_secret":"demo-secret"}
                token = "notify-token"
            else:
                assert url.hostname == "open.feishu.cn"
                assert data == {"app_id":"cli_login", "app_secret":"login-key"}
                token = "tenant-token"
            calls.append(token)
            return io.BytesIO(json.dumps({"code":0, "tenant_access_token":token}).encode())
        assert url.hostname == "open.feishu.cn" and url.path == "/open-apis/authen/v2/oauth/token"
        assert data["client_id"] == "cli_login" and data["client_secret"] == "login-key"
        return io.BytesIO(b'{"code":0,"access_token":"user-token"}')

    monkeypatch.setattr(urllib.request, "urlopen", transport)
    assert sso.api.tenant_access_token() == "notify-token"
    assert check_login() == 0
    assert "login-key" not in repr(sso.config())
    assert parse_qs(urlsplit(sso.authorize(sso.config(), "state", "verifier")).query)["client_id"] == ["cli_login"]
    client = site.test_client()
    owner_id = db.get_user_by_username("owner")["id"]
    db.update_user(owner_id, feishu_open_id="ou_teacher")
    # Matching text in another app's open_id cannot imply the same employee.
    assert complete(client) == CONFIRM
    assert complete(client, "owner") == "/platforms"
    client.get("/logout")
    assert complete(client) == "/platforms"
    assert client.get("/api/admin/check").json["user_id"] == owner_id
    assert db.get_user_by_id(owner_id)["feishu_open_id"] == "ou_teacher"
    assert sso.api.tenant_access_token() == "notify-token"
    assert calls == ["notify-token","tenant-token"]
    assert len(db.list_users()) == 1


@pytest.mark.parametrize("key", sso.LOGIN_KEYS)
def test_partial_login_credentials_never_mix_with_notifications(site, org, monkeypatch, key, capsys):
    from scripts.check_feishu_login import main
    monkeypatch.setenv(key, "cli_partial")
    monkeypatch.setenv("SECRET_KEY", "test")
    assert sso.config() is None
    assert main() == 1
    assert next(k for k in sso.LOGIN_KEYS if k != key) in capsys.readouterr().out
    assert "使用飞书登录" not in site.test_client().get("/login").text
    assert sso.api.is_configured()


def test_standalone_login_ignores_notification_configuration(site, org, monkeypatch):
    monkeypatch.setenv("FEISHU_LOGIN_APP_ID", "cli_demo")
    monkeypatch.setenv("FEISHU_LOGIN_APP_SECRET", "demo-secret")
    monkeypatch.delenv("FEISHU_APP_ID")
    monkeypatch.delenv("FEISHU_APP_SECRET")
    assert not sso.api.is_configured()
    client = site.test_client()
    assert client.post(CONFIRM, data=pending(client)).location == "/app/handbook"
    monkeypatch.setenv("FEISHU_APP_ID", "cli_another_bot")
    monkeypatch.setenv("FEISHU_APP_SECRET", "other-secret")
    client.get("/logout")
    assert complete(client) == "/app/handbook"
    assert len(db.list_users()) == 2


def test_returning_teacher_resumes_after_group_cache_expiry(site, org, monkeypatch):
    from staff_learning import LearningAccess
    client = site.test_client()
    assert client.post(CONFIRM, data=pending(client)).location == "/app/handbook"
    with client.session_transaction() as data:
        uid = data["user_id"]
        assert data.permanent and "_feishu_flow" not in data
    assert site.permanent_session_lifetime.days == 7
    cookie = client.get_cookie("session")
    assert cookie.expires and cookie.http_only
    reopened = site.test_client()
    reopened.set_cookie("session", cookie.value)
    sso._cache["until"] = 0
    def no_new_oauth(*args):
        pytest.fail("Unexpected new Feishu authorization")

    monkeypatch.setattr(sso, "authorize", no_new_oauth)
    for url in ("/login", "/login?next=https://example.invalid", "/auth/feishu"):
        result = reopened.get(url)
        assert result.status_code == 303 and result.location == "/app/handbook"
        assert result.cache_control.no_store
    with db.Session(db.engine) as sess:
        sess.add(LearningAccess(uid=uid, enrolled=datetime.utcnow(), home="journey"))
        sess.commit()
    assert reopened.get("/login").location == "/app/journey"
    with reopened.session_transaction() as data:
        assert data["user_id"] == uid and "_feishu_flow" not in data


@pytest.mark.parametrize("case", ["logout", "expired", "left_group", "offline", "inactive", "unlinked"])
def test_returning_staff_requires_valid_feishu_session(site, org, monkeypatch, case):
    from datetime import timedelta
    client = site.test_client()
    assert complete(client, "owner") == "/platforms"
    assert client.get("/login").location == "/platforms"
    if case == "logout":
        assert client.post("/api/admin/logout").status_code == 200
    elif case == "expired":
        monkeypatch.setitem(site.config, "PERMANENT_SESSION_LIFETIME", timedelta(seconds=-1))
    elif case in ("left_group", "offline"):
        sso._cache.clear()
        if case == "left_group":
            org[1].clear()
        else:
            monkeypatch.setattr(sso, "fetch_members", lambda cfg: (_ for _ in ()).throw(TimeoutError()))
    else:
        with db.Session(db.engine) as sess:
            owner = sess.get(db.User, db.get_user_by_username("owner")["id"])
            if case == "inactive":
                owner.is_active = 0
            else:
                owner.feishu_login_subject = None
            sess.commit()
    result = client.get("/login")
    assert result.status_code == 200 and "使用飞书登录" in result.text
    assert client.get("/api/app/boot").status_code == 401


def test_resume_keeps_explicit_password_link_and_error_pages(site, org):
    client = site.test_client()
    assert complete(client, "owner") == "/platforms"
    for url, text in (("/login?mode=link", "验证并前往飞书"),
                      ("/login?mode=password", "账号密码登录"),
                      ("/login?feishu=cancelled", "授权已取消")):
        result = client.get(url)
        assert result.status_code == 200 and text in result.text
    assert login(site, "owner").get("/login").status_code == 200
