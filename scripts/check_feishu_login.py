"""Run in the website's environment. Reads the group without writing users or messages."""
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import feishu_login as sso


def main():
    required = (*sso.credential_keys(), "FEISHU_LOGIN_TENANT_KEY",
                "FEISHU_LOGIN_CHAT_ID", "FEISHU_LOGIN_REDIRECT_URI", "SECRET_KEY")
    missing = [key for key in required if not os.getenv(key, "").strip()]
    if missing:
        print("缺少配置 " + "、".join(missing))
        return 1
    cfg = sso.config()
    if not cfg or os.environ["SECRET_KEY"] == "dev-key-change-in-production":
        print("请检查应用、群 ID、企业标识、HTTPS 回调 URL 和会话密钥。")
        return 1
    print("使用独立登录配置" if sso.credential_keys() == sso.LOGIN_KEYS else "使用原共用应用配置")
    try:
        members = sso.fetch_members(cfg)
    except sso.API_ERRORS:
        print("无法读取群。请检查应用凭证、群 ID、查看群成员权限、群机器人和服务器网络。")
        return 1
    if not members:
        print("未读到符合条件的成员，请核对群和企业标识。")
        return 1
    print(f"已读取指定群，共 {len(members)} 个成员标识。请再用本人账号验证网页授权和回调。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
