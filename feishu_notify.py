"""飞书预约通知：以企业自建应用身份推送给对应顾问。

配置（环境变量）：
    FEISHU_APP_ID / FEISHU_APP_SECRET   自建应用凭证（必需）
    FEISHU_BOOKING_FALLBACK_OPEN_IDS    兜底接收人 open_id，逗号分隔（可选）
    FEISHU_API_BASE                     默认 https://open.feishu.cn（可选）
    FEISHU_TIMEOUT                      单次请求超时秒数，默认 5（可选）

发送动作在后台线程执行，预约接口不会因飞书接口变慢而阻塞。
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from typing import Any, Dict, List, Optional

import db as _db

_EVENT_LABEL = {
    "created": ("新预约", "blue", "待处理"),
    "completed": ("预约已完成", "green", "已完成"),
    "cancelled": ("预约已取消", "grey", "已取消"),
}

_token_lock = threading.Lock()
_token_cache: Dict[str, Any] = {"token": "", "expires_at": 0.0}


class FeishuError(RuntimeError):
    """飞书接口返回错误或配置缺失。"""

    def __init__(self, message, *, code=None):
        super().__init__(message)
        self.code = code


def _app_credentials() -> tuple:
    return (
        (os.environ.get("FEISHU_APP_ID") or "").strip(),
        (os.environ.get("FEISHU_APP_SECRET") or "").strip(),
    )


def is_configured() -> bool:
    app_id, app_secret = _app_credentials()
    return bool(app_id and app_secret)


def _api_base() -> str:
    return (os.environ.get("FEISHU_API_BASE") or "https://open.feishu.cn").rstrip("/")


def _timeout() -> float:
    try:
        return float(os.environ.get("FEISHU_TIMEOUT") or 5)
    except ValueError:
        return 5.0


def _post(path: str, payload: Dict[str, Any], token: str = "", *,
          base_url: Optional[str] = None) -> Dict[str, Any]:
    headers = {"Content-Type": "application/json; charset=utf-8"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(
        f"{base_url or _api_base()}{path}",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=_timeout()) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")
        try:
            body = json.loads(detail)
        except ValueError:
            body = None
        code = body.get("code") if isinstance(body, dict) else None
        raise FeishuError(f"HTTP {exc.code}: {detail[:300]}", code=code) from exc
    except urllib.error.URLError as exc:
        raise FeishuError(f"网络错误: {exc.reason}") from exc
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise FeishuError(f"响应不是 JSON: {raw[:300]}") from exc


def _error_message(resp: Dict[str, Any]) -> str:
    return f"code={resp.get('code')} msg={resp.get('msg') or resp.get('error') or '未知错误'}"


def tenant_access_token(force_refresh: bool = False) -> str:
    """获取并缓存 tenant_access_token（提前 60 秒过期）。"""
    app_id, app_secret = _app_credentials()
    if not app_id or not app_secret:
        raise FeishuError("未配置 FEISHU_APP_ID / FEISHU_APP_SECRET")
    now = time.time()
    with _token_lock:
        if not force_refresh and _token_cache["token"] and _token_cache["expires_at"] > now + 60:
            return _token_cache["token"]
        resp = _post("/open-apis/auth/v3/tenant_access_token/internal",
                     {"app_id": app_id, "app_secret": app_secret})
        if not isinstance(resp, dict):
            raise FeishuError("飞书未返回有效的应用凭证")
        if resp.get("code") != 0 or not resp.get("tenant_access_token"):
            raise FeishuError(f"获取 tenant_access_token 失败：{_error_message(resp)}")
        _token_cache["token"] = resp["tenant_access_token"]
        _token_cache["expires_at"] = now + int(resp.get("expire") or 7200)
        return _token_cache["token"]


def resolve_open_id(identifier: str) -> str:
    """使用飞书通讯录中的成员邮箱查询 open_id，也接受直接填写 ID。"""
    value = (identifier or "").strip()
    if not value:
        raise FeishuError("请输入飞书邮箱或 open_id")
    if value.startswith("ou_"):
        return value
    open_id = _lookup_open_id({"emails": [value]})
    if open_id:
        return open_id
    raise FeishuError(
        "飞书未返回该邮箱的成员 ID。请核对通讯录成员资料中的「邮箱」及应用的通讯录权限范围，"
        "或填写该成员在通知应用中的 Open ID（以 ou_ 开头）。"
    )


def resolve_open_id_by_mobile(mobile: str) -> str:
    return _lookup_open_id({"mobiles": [mobile]})


def _lookup_open_id(payload: Dict[str, Any]) -> str:
    resp = _post(
        "/open-apis/contact/v3/users/batch_get_id?user_id_type=open_id",
        payload,
        token=tenant_access_token(),
    )
    if resp.get("code") != 0:
        raise FeishuError(f"查询飞书用户失败：{_error_message(resp)}")
    for item in (resp.get("data") or {}).get("user_list") or []:
        open_id = (item.get("user_id") or "").strip()
        if open_id.startswith("ou_"):
            return open_id
    return ""


def send_text(open_id: str, text: str) -> Dict[str, Any]:
    return _send(open_id, "text", {"text": text})


def send_card(open_id: str, card: Dict[str, Any]) -> Dict[str, Any]:
    return _send(open_id, "interactive", card)


def _send(open_id: str, msg_type: str, content: Dict[str, Any]) -> Dict[str, Any]:
    open_id = (open_id or "").strip()
    if not open_id:
        raise FeishuError("接收人 open_id 为空")
    resp = _post(
        "/open-apis/im/v1/messages?receive_id_type=open_id",
        {
            "receive_id": open_id,
            "msg_type": msg_type,
            "content": json.dumps(content, ensure_ascii=False),
        },
        token=tenant_access_token(),
    )
    if resp.get("code") != 0:
        raise FeishuError(f"发送消息失败：{_error_message(resp)}")
    return resp


def _format_time(value: Optional[str]) -> str:
    if not value:
        return "-"
    try:
        return datetime.fromisoformat(value).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return value


def _booking_card(booking: Dict[str, Any], event: str) -> Dict[str, Any]:
    label, color, status = _EVENT_LABEL[event]
    fields = [
        ("时间", _format_time(booking.get("appointment_time"))),
        ("顾问", booking.get("advisor_name") or "未指定"),
        ("学校", booking.get("school") or "-"),
        ("状态", status),
    ]
    elements: List[Dict[str, Any]] = [{
        "tag": "div",
        "fields": [
            {"is_short": True, "text": {"tag": "lark_md", "content": f"**{k}**\n{v}"}}
            for k, v in fields
        ],
    }]
    notes = (booking.get("notes") or "").strip()
    if notes:
        elements.append({"tag": "hr"})
        elements.append({
            "tag": "div",
            "text": {"tag": "lark_md", "content": f"**备注**\n{notes}"},
        })
    return {
        "config": {"wide_screen_mode": True},
        "header": {
            "template": color,
            "title": {"tag": "plain_text", "content": f"{label} · {booking.get('student_name') or '学生'}"},
        },
        "elements": elements,
    }


def _fallback_open_ids() -> List[str]:
    raw = (os.environ.get("FEISHU_BOOKING_FALLBACK_OPEN_IDS") or "").replace("，", ",")
    return [part.strip() for part in raw.split(",") if part.strip()]


def _resolve_recipients(booking: Dict[str, Any]) -> List[str]:
    """接收人 = 预约对应顾问 + 所有已绑定飞书的管理员（管理员默认全量接收）。"""
    open_ids = _db.get_feishu_open_ids_for_advisor(booking.get("advisor_name") or "")
    for open_id in _db.get_feishu_open_ids_for_admins():
        if open_id not in open_ids:
            open_ids.append(open_id)
    if not open_ids:
        open_ids = _fallback_open_ids()
    return open_ids


def notify_booking(booking_id: int, event: str) -> None:
    """预约状态变更后异步通知对应顾问；未配置飞书时静默跳过。"""
    if not is_configured():
        return
    threading.Thread(
        target=_deliver,
        args=(int(booking_id), event),
        name=f"feishu-booking-{booking_id}",
        daemon=True,
    ).start()


def _deliver(booking_id: int, event: str) -> None:
    try:
        booking = _db.get_booking_notification(booking_id)
        if not booking:
            print(f"[feishu] 预约 {booking_id} 不存在，跳过通知")
            return
        recipients = _resolve_recipients(booking)
        if not recipients:
            print(f"[feishu] 预约 {booking_id} 无可通知的飞书接收人（顾问未绑定且未配置兜底）")
            return
        card = _booking_card(booking, event)
        for open_id in recipients:
            try:
                send_card(open_id, card)
            except FeishuError as exc:
                print(f"[feishu] 预约 {booking_id} 推送给 {open_id} 失败：{exc}")
    except Exception as exc:  # 通知失败不影响主流程
        print(f"[feishu] 预约 {booking_id} 通知异常：{exc}")
