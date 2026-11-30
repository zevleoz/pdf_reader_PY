import * as React from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { errorText, getJSON, postJSON } from "@/lib/api";
import PageHeader from "@/shell/PageHeader";

type Profile = {
  ok: boolean;
  username: string;
  display_name: string;
  role: string;
  role_label: string;
  feishu_bound: boolean;
  error?: string;
};

type ProfileState =
  | { status: "loading" }
  | { status: "ready"; profile: Profile }
  | { status: "error"; error: string };

function FeishuNotifications({ initiallyBound }: { initiallyBound: boolean }) {
  const [bound, setBound] = React.useState(initiallyBound);
  const [mobile, setMobile] = React.useState("");
  const [code, setCode] = React.useState("");
  const [challengeId, setChallengeId] = React.useState("");
  const [busy, setBusy] = React.useState<"send" | "verify" | null>(null);
  const [cooldown, setCooldown] = React.useState(false);
  const [error, setError] = React.useState("");
  const [notice, setNotice] = React.useState("");

  React.useEffect(() => {
    if (!cooldown) return;
    const timer = window.setTimeout(() => setCooldown(false), 60_000);
    return () => window.clearTimeout(timer);
  }, [cooldown]);

  async function requestCode(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || cooldown) return;
    setBusy("send");
    setError("");
    setNotice("");
    try {
      const result = await postJSON<{ ok: true; challenge_id: string }>("/api/account/feishu/code", { mobile });
      setChallengeId(result.challenge_id);
      setCode("");
      setCooldown(true);
      setNotice("请查看飞书机器人私聊。验证码 10 分钟内有效，60 秒后可重新获取。");
    } catch (err) {
      setError(errorText(err, "暂时无法获取验证码"));
    } finally {
      setBusy(null);
    }
  }

  async function verifyCode(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !challengeId) return;
    setBusy("verify");
    setError("");
    setNotice("");
    try {
      await postJSON("/api/account/feishu/verify", { challenge_id: challengeId, code });
      setBound(true);
      setChallengeId("");
      setMobile("");
      setCode("");
      setNotice("飞书已绑定，预约通知将发到这个飞书账号。");
    } catch (err) {
      setError(errorText(err, "验证码校验失败"));
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className="mt-7 max-w-[560px] border-t-2 border-rule pt-[9px]" aria-labelledby="settings-feishu-title">
      <div className="mb-2.5 flex items-center justify-between gap-2">
        <h2 id="settings-feishu-title" className="text-sm font-bold">飞书预约通知</h2>
        <span className={bound ? "text-xs text-s0" : "text-xs text-mute"}>{bound ? "已绑定" : "未绑定"}</span>
      </div>

      <form className="space-y-2" onSubmit={(event) => void requestCode(event)}>
        <Label htmlFor="set-feishu-mobile">飞书绑定手机号</Label>
        <div className="grid gap-2 sm:grid-cols-[1fr_auto]">
          <Input
            id="set-feishu-mobile"
            type="tel"
            autoComplete="tel"
            value={mobile}
            maxLength={32}
            required
            disabled={busy !== null}
            aria-describedby="set-feishu-mobile-help"
            onChange={(event) => {
              setMobile(event.target.value);
              setChallengeId("");
              setCode("");
              setError("");
              setNotice("");
            }}
          />
          <Button type="submit" variant="outline" disabled={busy !== null || cooldown || !mobile.trim()}>
            {busy === "send" ? "正在发送…" : "获取飞书验证码"}
          </Button>
        </div>
        <p id="set-feishu-mobile-help" className="text-xs text-mute">
          验证码发到飞书私聊。境外号码请加区号。{bound ? "验证通过后才会替换现有绑定。" : ""}
        </p>
      </form>

      {challengeId ? (
        <form className="mt-4 space-y-2" onSubmit={(event) => void verifyCode(event)}>
          <Label htmlFor="set-feishu-code">6 位验证码</Label>
          <div className="grid gap-2 sm:grid-cols-[1fr_auto]">
            <Input
              id="set-feishu-code"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              value={code}
              disabled={busy !== null}
              onChange={(event) => setCode(event.target.value.replace(/\D/g, ""))}
            />
            <Button type="submit" disabled={busy !== null || code.length !== 6}>
              {busy === "verify" ? "正在验证…" : "验证并绑定"}
            </Button>
          </div>
          <p className="text-xs text-mute">收不到验证码时，请核对飞书绑定手机号，或请管理员检查通知应用的可用范围。</p>
        </form>
      ) : null}

      {error ? <p role="alert" className="mt-2 text-sm text-attention">{error}</p> : null}
      {notice ? <p role="status" className="mt-2 text-sm text-s0">{notice}</p> : null}
    </section>
  );
}

export default function Settings() {
  const [profileState, setProfileState] = React.useState<ProfileState>({ status: "loading" });
  const [current, setCurrent] = React.useState("");
  const [next, setNext] = React.useState("");
  const [confirm, setConfirm] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const [notice, setNotice] = React.useState("");

  React.useEffect(() => {
    let cancelled = false;
    getJSON<Profile>("/api/account")
      .then((data) => {
        if (cancelled) return;
        if (!data.ok) {
          setProfileState({ status: "error", error: data.error || "无法载入账号信息" });
          return;
        }
        setProfileState({ status: "ready", profile: data });
      })
      .catch((err) => {
        if (cancelled) return;
        setProfileState({ status: "error", error: errorText(err, "无法载入账号信息") });
      });
    return () => {
      cancelled = true;
    };
  }, []);

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setError("");
    setNotice("");
    if (!current) {
      setError("请输入当前密码");
      return;
    }
    if (!next) {
      setError("请输入新密码");
      return;
    }
    if (next !== confirm) {
      setError("两次输入的新密码不一致");
      return;
    }
    setBusy(true);
    try {
      const data = await postJSON<{ ok: boolean; message?: string; error?: string }>(
        "/api/account/password",
        { current_password: current, new_password: next, confirm_password: confirm },
      );
      if (!data.ok) {
        setError(data.error || "修改失败");
        return;
      }
      setCurrent("");
      setNext("");
      setConfirm("");
      setNotice(data.message || "密码已修改。");
    } catch (err) {
      setError(errorText(err, "修改失败"));
    } finally {
      setBusy(false);
    }
  }

  const profile = profileState.status === "ready" ? profileState.profile : null;
  const canBindFeishu = profile?.role === "admin" || profile?.role === "advisor";

  return (
    <div>
      <PageHeader title="个人设置" />

      {profileState.status === "loading" ? (
        <p className="text-mute">正在载入账号信息…</p>
      ) : null}

      {profileState.status === "error" ? (
        <div className="border-t-2 border-rule px-4 py-11 text-center">
          <b className="mb-1 block text-base text-ink">无法载入账号信息</b>
          <p className="text-sm text-mute">{profileState.error}</p>
        </div>
      ) : null}

      {profile ? (
        <>
          <section className="max-w-[560px] border-t-2 border-rule pt-[9px]" aria-labelledby="settings-account-title">
            <h2 id="settings-account-title" className="mb-2.5 text-sm font-bold">
              当前账号
            </h2>
            <dl className="grid gap-1.5 text-sm">
              <div className="flex gap-3">
                <dt className="w-16 shrink-0 text-mute">登录名</dt>
                <dd className="font-mono">{profile.username}</dd>
              </div>
              <div className="flex gap-3">
                <dt className="w-16 shrink-0 text-mute">身份</dt>
                <dd>{profile.role_label}</dd>
              </div>
            </dl>
            <p className="mt-2 text-xs text-mute">登录名与身份由管理员维护，不在此修改。</p>
          </section>

          {canBindFeishu ? <FeishuNotifications initiallyBound={profile.feishu_bound} /> : null}

          <section
            className="mt-7 max-w-[560px] border-t-2 border-rule pt-[9px]"
            aria-labelledby="settings-password-title"
          >
            <h2 id="settings-password-title" className="mb-2.5 text-sm font-bold">
              修改密码
            </h2>
            <form className="space-y-3" onSubmit={(event) => void submit(event)}>
              <div className="grid gap-1.5">
                <Label htmlFor="set-current">当前密码</Label>
                <Input
                  id="set-current"
                  type="password"
                  value={current}
                  autoComplete="current-password"
                  placeholder="当前密码"
                  disabled={busy}
                  onChange={(event) => setCurrent(event.target.value)}
                />
              </div>

              <div className="grid gap-1.5">
                <Label htmlFor="set-new">新密码</Label>
                <Input
                  id="set-new"
                  type="password"
                  value={next}
                  autoComplete="new-password"
                  placeholder="新密码"
                  disabled={busy}
                  onChange={(event) => setNext(event.target.value)}
                />
              </div>

              <div className="grid gap-1.5">
                <Label htmlFor="set-confirm">确认新密码</Label>
                <Input
                  id="set-confirm"
                  type="password"
                  value={confirm}
                  autoComplete="new-password"
                  placeholder="再次输入新密码"
                  disabled={busy}
                  onChange={(event) => setConfirm(event.target.value)}
                />
              </div>

              <Button type="submit" className="w-full" disabled={busy}>
                {busy ? "正在更新…" : "更新密码"}
              </Button>

              {error ? (
                <p role="status" className="text-sm text-attention">
                  {error}
                </p>
              ) : null}
              {notice ? (
                <p role="status" className="text-sm text-s0">
                  {notice}
                </p>
              ) : null}

              <p className="text-xs leading-relaxed text-mute">
                修改成功后当前登录状态保持有效，下次登录请使用新密码。密码只提交给服务端校验，不会保存在浏览器中。
              </p>
            </form>
          </section>
        </>
      ) : null}
    </div>
  );
}
