import * as React from "react";
import { Link } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { deleteJSON, errorText, getJSON, postJSON } from "@/lib/api";
import { cn } from "@/lib/utils";

type Account = { exists: boolean; username: string; is_active?: number; created_at?: string | null };
export type HandoffBooking = {
  id: number;
  student_id: number | null;
  student_name: string;
  student_nickname?: string;
  understands_basic_chinese?: boolean | null;
  chinese_at_native_level?: boolean | null;
  parent_name?: string;
  parent_phone?: string;
  student_code: string;
  appointment_date: string;
  appointment_slot: string;
  location_name: string;
  status: string;
  can_cancel?: boolean;
  can_delete?: boolean;
  source_label: string;
  requester_name: string;
  assessor_name: string;
  account: Account;
  portal_url: string;
};

function Row({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[76px_minmax(0,1fr)] gap-2 border-b border-line py-1.5 text-[13.5px]">
      <span className="text-mute">{label}</span>
      <span className="min-w-0 break-words">{value}</span>
    </div>
  );
}

type HandoffProps = {
  bookingId: number;
  onClose?: () => void;
  showScheduleLink?: boolean;
  onBookingChange?: (deleted: boolean) => void;
  onAccountChange?: (id: number, account: Account) => void;
};

export default function HandoffPanel(props: HandoffProps) {
  return <BookingDetails key={props.bookingId} {...props} />;
}

function BookingDetails({ bookingId, onClose, showScheduleLink = true, onAccountChange, onBookingChange }: HandoffProps) {
  const [booking, setBooking] = React.useState<HandoffBooking | null>(null);
  const [password, setPassword] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [err, setErr] = React.useState("");
  const [notice, setNotice] = React.useState("");

  const load = React.useCallback(async () => {
    try {
      const r = await getJSON<{ booking: HandoffBooking }>("/api/booking/" + bookingId + "/handoff");
      setBooking(r.booking);
      setErr("");
    } catch (e) {
      setErr(errorText(e, "无法载入预约"));
    }
  }, [bookingId]);

  React.useEffect(() => {
    setPassword("");
    setNotice("");
    void load();
  }, [load]);

  async function issue(reset = false) {
    if (busy) return;
    if (reset && !window.confirm("重置后旧密码立即失效，确认继续？")) return;
    setBusy(true);
    setErr("");
    try {
      const r = await postJSON<{ username: string; password: string | null; created: boolean }>(
        "/api/booking/" + bookingId + "/handoff" + (reset ? "/reset" : "/account"),
      );
      setPassword(r.password || "");
      setNotice(r.created ? "账号已生成" : reset ? "密码已重置" : "账号已存在，未重置密码");
      if (booking) {
        const account = { ...booking.account, exists: true, username: r.username };
        setBooking({ ...booking, account });
        onAccountChange?.(bookingId, account);
      }
    } catch (e) {
      setErr(errorText(e, "操作失败"));
    } finally {
      setBusy(false);
    }
  }

  async function changeBooking(remove: boolean) {
    if (busy || !booking) return;
    const who = [booking.student_name, booking.location_name, booking.appointment_date, booking.appointment_slot].join(" · ");
    const message = remove ? "永久删除这条预约？学生档案将保留。" : "取消这次预约？时段将释放，请另行通知家长。";
    if (!window.confirm(who + "\n\n" + message)) return;
    setBusy(true);
    setErr("");
    setNotice("");
    try {
      const path = "/api/booking/" + bookingId;
      if (remove) {
        await deleteJSON(path);
      } else {
        await postJSON(path + "/cancel");
        setPassword("");
        await load();
        setNotice("预约已取消，时段已释放。");
      }
      onBookingChange?.(remove);
    } catch (e) {
      setErr(errorText(e, "操作失败"));
    } finally {
      setBusy(false);
    }
  }

  async function copyAll() {
    if (!booking) return;
    const lines = [
      "学生：" + booking.student_name + "（" + booking.student_code + "）",
      "预约：" + booking.appointment_date + " " + booking.appointment_slot + " · " + booking.location_name,
      "账号：" + booking.account.username,
      password ? "密码：" + password : "",
      "登录：" + window.location.origin + booking.portal_url,
    ].filter(Boolean);
    try {
      await navigator.clipboard.writeText(lines.join("\n"));
      setNotice("已复制交接信息");
    } catch {
      setErr("浏览器不允许复制，请手动选择");
    }
  }

  if (!booking) {
    return (
      <div>
        <h3 className="text-[17px] font-bold">预约交接</h3>
        {err ? <p className="mt-2 text-[13px] text-attention">{err}</p> : <p className="mt-2 text-[13px] text-mute">正在载入…</p>}
      </div>
    );
  }

  const canReset = booking.account.exists && booking.status !== "cancelled";
  return (
    <div>
      <div className="mb-3 flex items-start gap-2">
        <div className="min-w-0">
          <h3 className="text-[17px] font-bold">
            {booking.student_name} · {booking.appointment_slot}
          </h3>
          <p className="mt-0.5 text-[12.5px] text-mute">
            {booking.student_code} · {booking.location_name} · {booking.appointment_date}
          </p>
        </div>
        {onClose ? (
          <Button variant="ghost" size="sm" className="ml-auto shadow-none" onClick={onClose}>
            关闭
          </Button>
        ) : null}
      </div>

      <div className="mb-3">
        {booking.status === "cancelled" && <Row label="状态" value="已取消" />}
        {booking.student_nickname && <Row label="学生常用名" value={booking.student_nickname} />}
        {typeof booking.chinese_at_native_level === "boolean" ? (
          <Row label="中文为母语或者达到母语水平" value={booking.chinese_at_native_level ? "是" : "否"} />
        ) : typeof booking.understands_basic_chinese === "boolean" && (
          <Row label="学生能看懂基本中文" value={booking.understands_basic_chinese ? "是" : "否"} />
        )}
        {booking.parent_phone && <Row label="家长手机号" value={booking.parent_phone} />}
        {booking.parent_name && <Row label="家长姓名" value={booking.parent_name} />}
        <Row label="来源" value={booking.source_label + (booking.requester_name ? " · 经办 " + booking.requester_name : "")} />
        <Row label="测评师" value={booking.assessor_name || <span className="text-mute">未分配</span>} />
      </div>

      <div className="border border-line bg-sunk p-3">
        <div className="flex items-center gap-2">
          <b className="text-[13.5px]">Y4 学生账号</b>
          <span className={cn("ml-auto text-[12px]", booking.account.exists ? "text-ink-2" : "text-mute")}>
            {booking.account.exists ? "已生成" : "待生成"}
          </span>
        </div>
        {booking.account.exists ? (
          <p className="mt-1 break-all font-mono text-[14px]">{booking.account.username}</p>
        ) : (
          <p className="mt-1 text-[12.5px] text-mute">生成账号后，请在离开前复制初始密码。</p>
        )}
        {password ? (
          <p className="mt-2 break-all bg-background px-2 py-1.5 font-mono text-[14px]">
            <span className="mr-2 font-sans text-xs text-mute">本次密码</span>{password}
          </p>
        ) : null}
        <div className="mt-2.5 flex flex-wrap gap-2">
          {!booking.account.exists && booking.status !== "cancelled" ? (
            <Button size="sm" className="shadow-none" disabled={busy} onClick={() => void issue(false)}>
              生成 Y4 账号
            </Button>
          ) : null}
          {canReset ? (
            <Button size="sm" variant="outline" className="border-rule shadow-none" disabled={busy} onClick={() => void issue(true)}>
              重置密码
            </Button>
          ) : null}
          <Button size="sm" variant={booking.account.exists ? "default" : "outline"} className="shadow-none" disabled={!booking.account.exists || busy || booking.status === "cancelled"} onClick={() => void copyAll()}>
            复制交接信息
          </Button>
        </div>
        <p className="mt-2 text-[12px] text-mute">学生入口：{booking.portal_url}</p>
      </div>

      {onBookingChange && (booking.can_cancel || booking.can_delete) && (
        <div className="mt-3 flex flex-wrap gap-2">
          {booking.can_cancel && <Button size="sm" variant="outline" className="text-attention shadow-none"
            disabled={busy} onClick={() => void changeBooking(false)}>取消预约</Button>}
          {booking.can_delete && <Button size="sm" variant="outline" className="text-attention shadow-none"
            disabled={busy} onClick={() => void changeBooking(true)}>永久删除预约</Button>}
        </div>
      )}

      {notice ? <p role="status" className="mt-2 text-[13px] text-ink-2">{notice}</p> : null}
      {err ? <p className="mt-2 text-[13px] text-attention">{err}</p> : null}

      {booking.student_code && showScheduleLink ? (
        <Link
          className="mt-3 inline-block text-[13px] font-semibold underline-offset-2 hover:underline"
          to={"/students/" + encodeURIComponent(booking.student_code) + "?tab=schedule&booking=" + bookingId}
        >
          到档案里分配测评师
        </Link>
      ) : null}
    </div>
  );
}
