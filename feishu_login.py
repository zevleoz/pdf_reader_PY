"""Feishu login for Institute staff. Message recipients are never credentials."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import threading
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlencode

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import db
import feishu_notify as api


class Denied(Exception):
    """Only fixed, public reason codes may cross the login redirect."""


@dataclass(frozen=True)
class Config:
    app: str
    tenant: str
    chat: str
    redirect: str


LOGIN_BASE = "https://open.feishu.cn"
LOGIN_KEYS = ("FEISHU_LOGIN_APP_ID", "FEISHU_LOGIN_APP_SECRET")
_token_lock = threading.Lock()
_token_cache = {}


def credential_keys():
    # Never mix credentials. Only old single-app deployments use the shared pair.
    if any(os.getenv(key, "").strip() for key in LOGIN_KEYS):
        return LOGIN_KEYS
    return ("FEISHU_APP_ID", "FEISHU_APP_SECRET")


def _credentials():
    return tuple(os.getenv(key, "").strip() for key in credential_keys())


def _secret(cfg):
    app, secret = _credentials()
    if app != cfg.app or not secret:
        raise api.FeishuError("登录应用配置已变更")
    return secret


def config():
    env = lambda name: os.getenv(name, "").strip()
    app, secret = _credentials()
    cfg = Config(app, env("FEISHU_LOGIN_TENANT_KEY"),
                 env("FEISHU_LOGIN_CHAT_ID"), env("FEISHU_LOGIN_REDIRECT_URI"))
    if (not secret or (credential_keys() != LOGIN_KEYS and api._api_base() != LOGIN_BASE)
            or not re.fullmatch(r"cli_[A-Za-z0-9_-]+", cfg.app)
            or not re.fullmatch(r"[A-Za-z0-9_-]+", cfg.tenant)
            or not re.fullmatch(r"oc_[A-Za-z0-9_-]+", cfg.chat)
            or not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]+)?/auth/feishu/callback", cfg.redirect)):
        return None
    return cfg


def authorize(cfg, state, verifier):
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return "https://accounts.feishu.cn/open-apis/authen/v1/authorize?" + urlencode({
        "client_id": cfg.app, "redirect_uri": cfg.redirect, "response_type": "code",
        "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
    })


def _get(path, token):
    request = urllib.request.Request(LOGIN_BASE + "/open-apis/" + path,
                                     headers={"Authorization": "Bearer " + token})
    with urllib.request.urlopen(request, timeout=api._timeout()) as response:
        result = json.load(response)
    if path == "authen/v1/user_info" and isinstance(result, dict):
        if result.get("code") in (20008, 20021, 20022, 20023):
            raise Denied("account")
    if not isinstance(result, dict) or result.get("code") != 0 or not isinstance(result.get("data"), dict):
        raise api.FeishuError("飞书未返回有效数据")
    return result["data"]


def _subject(cfg, open_id):
    return hashlib.sha256(f"{cfg.app}:{cfg.tenant}:{open_id}".encode()).hexdigest()


def _check_token_error(code):
    if code in (20003, 20004, 20049, 20065):
        raise Denied("invalid")
    if code in (20008, 20066):
        raise Denied("account")
    if code == 20010:
        raise Denied("scope")


def identity(cfg, code, verifier):
    try:
        result = api._post("/open-apis/authen/v2/oauth/token", {
            "client_id": cfg.app, "client_secret": _secret(cfg),
            "code": code, "grant_type": "authorization_code", "redirect_uri": cfg.redirect,
            "code_verifier": verifier,
        }, base_url=LOGIN_BASE)
    except api.FeishuError as exc:
        _check_token_error(exc.code)
        raise
    if isinstance(result, dict):
        _check_token_error(result.get("code"))
    if (not isinstance(result, dict) or result.get("code", 0) != 0 or result.get("error")
            or not isinstance(result.get("access_token"), str) or not result["access_token"]):
        raise api.FeishuError("飞书登录授权失败")
    profile = _get("authen/v1/user_info", result["access_token"])
    if not profile.get("tenant_key"):
        raise api.FeishuError("缺少企业标识")
    if profile.get("tenant_key") != cfg.tenant:
        raise Denied("tenant")
    oid = profile.get("open_id")
    if not isinstance(oid, str) or not re.fullmatch(r"ou_[A-Za-z0-9_-]{1,97}", oid):
        raise Denied("invalid")
    name = profile.get("name")
    return oid, (name.strip()[:100] if isinstance(name, str) else "") or "麦田老师"


def _login_token(cfg):
    # Login and notification apps can be in different tenants. Never reuse a bot token.
    secret = _secret(cfg)
    key = (cfg.app, hashlib.sha256(secret.encode()).digest())
    with _token_lock:
        now = time.monotonic()
        if _token_cache.get("key") == key and _token_cache["until"] > now:
            return _token_cache["token"]
        result = api._post("/open-apis/auth/v3/tenant_access_token/internal",
                           {"app_id": cfg.app, "app_secret": secret}, base_url=LOGIN_BASE)
        if (not isinstance(result, dict) or result.get("code") != 0
                or not isinstance(result.get("tenant_access_token"), str)
                or not result["tenant_access_token"]):
            raise api.FeishuError("无法获取登录应用的群访问凭证")
        token = result["tenant_access_token"]
        _token_cache.update(key=key, token=token, until=now + int(result.get("expire") or 7200) - 60)
        return token


def fetch_members(cfg):
    token = _login_token(cfg)
    members, seen = set(), set()
    params = {"member_id_type": "open_id", "page_size": 100}
    for _ in range(100):
        data = _get(f"im/v1/chats/{cfg.chat}/members?" + urlencode(params), token)
        if not isinstance(data.get("items"), list):
            raise api.FeishuError("无法获取群成员")
        for item in data["items"]:
            if not isinstance(item, dict) or item.get("member_id_type", "open_id") != "open_id":
                continue
            oid = item.get("member_id")
            if isinstance(oid, str) and oid.startswith("ou_") and item.get("tenant_key", cfg.tenant) == cfg.tenant:
                members.add(_subject(cfg, oid))
        if data.get("has_more") is False:
            return members
        cursor = data.get("page_token")
        if not isinstance(cursor, str) or not cursor or cursor in seen:
            break
        seen.add(cursor)
        params["page_token"] = cursor
    raise api.FeishuError("群成员分页异常")


# Login always fetches a fresh list. Recheck active sessions at most every five minutes
# per worker, keeping only pseudonymous membership keys, never OAuth credentials.
_cache = {}
_lock = threading.Lock()
API_ERRORS = (api.FeishuError, OSError, ValueError, TypeError, TimeoutError)


def member(cfg, subject, *, fresh=False):
    with _lock:
        if fresh or _cache.get("config") != cfg or _cache.get("until", 0) <= time.monotonic():
            _cache.clear()
            try:
                roster = fetch_members(cfg)
            except API_ERRORS:
                _cache.update(config=cfg, until=time.monotonic() + 10, members=set())
                raise
            _cache.update(config=cfg, until=time.monotonic() + 300, members=roster)
        return subject in _cache["members"]


def active_binding(uid, subject):
    with Session(db.engine) as sess:
        return sess.scalar(select(db.User.id).where(
            db.User.id == uid, db.User.is_active == 1,
            db.User.feishu_login_subject == subject,
        )) is not None


def session_allowed(subject):
    cfg = config()
    try:
        return bool(cfg and member(cfg, subject))
    except API_ERRORS:
        return False


@dataclass(frozen=True)
class Pending:
    ticket: str


def _digest(cfg, ticket):
    return hashlib.sha256(json.dumps([cfg.app, cfg.tenant, cfg.chat, cfg.redirect, ticket]).encode()).hexdigest()


def _issue(cfg, oid, name):
    ticket = secrets.token_urlsafe(32)
    now = datetime.utcnow()
    with Session(db.engine) as sess:
        sess.execute(delete(db.FeishuEnrollment).where(db.FeishuEnrollment.expires_at <= now))
        sess.add(db.FeishuEnrollment(digest=_digest(cfg, ticket), open_id=oid, display_name=name,
                                     expires_at=now + timedelta(minutes=5)))
        sess.commit()
    return Pending(ticket)


def discard(cfg, ticket):
    with Session(db.engine) as sess:
        sess.execute(delete(db.FeishuEnrollment).where(db.FeishuEnrollment.digest == _digest(cfg, ticket)))
        sess.commit()


def enrollment(cfg, ticket, *, consume=False):
    # Flask sessions are signed cookies. Consume in the database across workers,
    # including when two requests arrive with the same pre-confirmation cookie.
    table = db.FeishuEnrollment
    valid = (table.digest == _digest(cfg, ticket), table.expires_at > datetime.utcnow())
    with Session(db.engine) as sess:
        row = sess.execute(select(table.open_id, table.display_name).where(*valid)).one_or_none()
        if not row:
            raise Denied("invalid")
        if consume:
            if sess.execute(delete(table).where(*valid)).rowcount != 1:
                raise Denied("invalid")
            sess.commit()
        return row


def confirm(cfg, ticket):
    oid, name = enrollment(cfg, ticket, consume=True)
    try:
        return _resolve(cfg, oid, name, None, confirmed=True)
    except IntegrityError:
        raise Denied("conflict") from None
    except API_ERRORS:
        raise Denied("unavailable") from None


def _resolve(cfg, oid, name, link, *, confirmed=False):
    subject = _subject(cfg, oid)
    if not member(cfg, subject, fresh=True):
        raise Denied("group")
    with Session(db.engine) as sess:
        uid = sess.scalar(select(db.User.id).where(db.User.feishu_login_subject == subject))
        if confirmed and uid is not None:
            raise Denied("conflict")
        if link:
            row = sess.get(db.User, link["uid"], with_for_update=True)
            if (not row or not row.is_active or row.role not in db.TEAM_ROLES
                    or row.feishu_login_subject not in (None, subject) or uid not in (None, row.id)
                    or not secrets.compare_digest(link["proof"], password_proof(row.password_hash, link["nonce"]))):
                raise Denied("conflict")
            uid = row.id
            # SQLite does not implement SELECT FOR UPDATE. Do not overwrite a
            # different binding or a password reset committed since the read.
            changed = sess.execute(update(db.User).where(
                db.User.id == uid, db.User.is_active == 1, db.User.role.in_(db.TEAM_ROLES),
                db.User.password_hash == row.password_hash,
                db.User.feishu_login_subject == row.feishu_login_subject,
            ).values(feishu_login_subject=subject))
            if changed.rowcount != 1:
                raise Denied("conflict")
            sess.commit()
        elif (uid is None and cfg.app == api._app_credentials()[0]
              and sess.scalar(select(db.User.id).where(
                  db.User.feishu_open_id == oid, db.User.role.in_(db.TEAM_ROLES)))):
            # Notification open_ids are meaningful only within the same application.
            raise Denied("link")
    if uid is None:
        if not confirmed:
            return _issue(cfg, oid, name)
        try:
            uid = db.create_user("fs_" + secrets.token_hex(6), "", "L1", display_name=name,
                                 _login_subject=subject)
        except ValueError:
            raise Denied("setup") from None
    user = db.get_user_by_id(uid)
    if not user or not user["is_active"] or user["role"] not in db.TEAM_ROLES:
        raise Denied("inactive")
    return user, subject


def password_proof(password_hash, nonce):
    return hashlib.sha256((nonce + ":" + password_hash).encode()).hexdigest()


def authenticate(cfg, code, flow):
    try:
        oid, name = identity(cfg, code, flow["verifier"])
        return _resolve(cfg, oid, name, flow.get("link"))
    except IntegrityError:
        raise Denied("conflict") from None
    except API_ERRORS:
        raise Denied("unavailable") from None
