import * as React from "react";

import { Button } from "@/components/ui/button";
import { errorText, postJSON } from "@/lib/api";
import { cn } from "@/lib/utils";

import { md, timeRange, wdOf, type Loc, type Slot } from "./model";

const RULE = "余位以校区日历为准。";

function Mark({ name }: { name: string }) {
  return (
    <span className="grid size-6 shrink-0 place-items-center bg-ink text-[11px] font-bold text-background" aria-hidden>
      {name.slice(0, 1)}
    </span>
  );
}

/** Keep the calendar's slot details and open the shared booking form. */
export function SlotPanel({ slot, cap, loc, bookingHref, onClose }: {
  slot: Slot;
  cap: number;
  loc: Loc;
  bookingHref: string | null;
  onClose: () => void;
}) {
  const limit = slot.capacity ?? cap;
  const left = limit - slot.count;
  const hidden = Math.max(0, slot.count - slot.bookings.length);
  const availableNames = (slot.assessors || []).map((a) => a.display_name);
  const assignedNames = slot.bookings.map((b) => b.assessor_name).filter(Boolean) as string[];

  const seats: React.ReactNode[] = slot.bookings.map((b) => (
    <span key={b.id} className="flex items-center gap-2 bg-sunk px-2.5 py-1.5 text-[13.5px] font-semibold">
      <Mark name={b.student_name} />
      {b.student_name}
      <small className="font-normal text-mute">{b.student_code}</small>
    </span>
  ));
  for (let i = 0; i < hidden; i++)
    seats.push(
      <span key={"h" + i} className="bg-sunk px-2.5 py-1.5 text-[13.5px] text-mute">
        已约
      </span>,
    );
  for (let i = 0; i < Math.max(0, left); i++)
    seats.push(
      <span key={"f" + i} className="border border-dashed border-line px-2.5 py-1.5 text-[13.5px] text-mute">
        空位
      </span>,
    );

  return (
    <div>
      <h3 className="text-[17px] font-bold">
        {md(slot.date)} {wdOf(slot.date)} {timeRange(slot.time)}
        <small className="ml-2 text-[13px] font-normal text-mute">{loc.name}</small>
      </h3>
      <p className="mb-3 mt-1 text-[13px] text-mute">
        已约 {slot.count} / {limit}
      </p>
      {availableNames.length || assignedNames.length ? (
        <div className="mb-3 space-y-0.5 text-[12.5px] text-mute">
          {availableNames.length ? <p>可约老师：{availableNames.join("、")}</p> : null}
          {assignedNames.length ? <p>已分配：{assignedNames.join("、")}</p> : null}
        </div>
      ) : null}
      <div className="mb-3 flex flex-col gap-1.5">{seats}</div>
      {left <= 0 ? (
        <div className="bg-tint px-3 py-2 text-[13.5px]">这个时段已满。试试其他时段。</div>
      ) : null}
      <div className="mt-3 flex flex-wrap gap-2">
        {bookingHref && <Button size="sm" className="shadow-none" asChild>
          <a href={bookingHref}>预约这个时段</a>
        </Button>}
        <Button variant="outline" size="sm" className="border-rule shadow-none" onClick={onClose}>关闭</Button>
      </div>
    </div>
  );
}

/** 右侧默认：本周预约 + 规则行。 */
export function WeekPanel({
  slots,
  cap,
  locName,
  onJump,
  onOpenBooking,
}: {
  slots: Slot[];
  cap: number;
  locName: string;
  onJump: (s: Slot) => void;
  onOpenBooking: (id: number) => void;
}) {
  void cap;
  const rows: { key: string; slot: Slot; name: string | null; code?: string; id?: number }[] = [];
  for (const s of slots) {
    s.bookings.forEach((b) => rows.push({
      key: "b" + b.id, slot: s, name: b.student_name, code: b.student_code, id: b.id,
    }));
    const hidden = s.count - s.bookings.length;
    if (hidden > 0) rows.push({ key: "h" + s.date + s.time, slot: s, name: null });
  }
  return (
    <div>
      <h2 className="mb-2 text-[17px] font-bold">
        本周预约<small className="ml-2 text-[13px] font-normal text-mute">{locName}</small>
      </h2>
      <div className="max-h-[380px] overflow-auto">
        {rows.length === 0 ? (
          <p className="text-mute">这一周还没有预约。</p>
        ) : (
          rows.map((r) => (
            <button
              key={r.key}
              type="button"
              className="flex w-full items-center gap-2.5 border-b border-line py-2 text-left hover:bg-sunk"
              onClick={() => (r.id ? onOpenBooking(r.id) : onJump(r.slot))}
            >
              <Mark name={r.name || "·"} />
              <span className="min-w-0 flex-1">
                <b className="block truncate text-[14px]">{r.name || "已约 " + (r.slot.count - r.slot.bookings.length) + " 人"}</b>
                {r.code ? <small className="text-mute">{r.code}</small> : null}
              </span>
              <span className="text-right font-mono text-[12.5px] text-mute">
                {md(r.slot.date)} {wdOf(r.slot.date)}
                <br />
                {timeRange(r.slot.time)}
              </span>
            </button>
          ))
        )}
      </div>
      <p className="mt-3 text-[12.5px] text-mute">{RULE}</p>
    </div>
  );
}

/** 右侧：分享预约链接（iframe 预览 + 话术）。 */
export function SendPanel({
  locs,
  loc,
  setLoc,
  onClose,
  notify,
}: {
  locs: Loc[];
  loc: Loc;
  setLoc: (id: number) => void;
  onClose: () => void;
  notify: (t: string, kind?: "ok" | "error") => void;
}) {
  const [source, setSource] = React.useState("internal");
  const [invite, setInvite] = React.useState("");
  const [inviteErr, setInviteErr] = React.useState("");
  React.useEffect(() => {
    let live = true;
    setInvite("");
    setInviteErr("");
    postJSON<{ url: string }>("/api/bookings/invite", { location_id: loc.id, source })
      .then((r) => live && setInvite(window.location.origin + r.url))
      .catch((e) => live && setInviteErr(errorText(e, "无法生成邀请链接")));
    return () => {
      live = false;
    };
  }, [loc.id, source]);
  const url = invite || window.location.origin + "/booking?family=1&loc=" + loc.id;
  async function copy() {
    try {
      await navigator.clipboard.writeText(url);
      notify("已复制");
    } catch {
      notify("浏览器不允许复制，请手动选择文字", "error");
    }
  }
  return (
    <div>
      <div className="mb-3 flex items-center gap-2">
        <h3 className="text-[17px] font-bold">分享预约链接</h3>
        <Button variant="ghost" size="sm" className="ml-auto shadow-none" onClick={onClose}>
          关闭
        </Button>
      </div>
      {locs.length > 1 ? (
        <select
          aria-label="办公室"
          className="mb-3 h-9 w-full border border-line bg-background px-2 text-[14px]"
          value={loc.id}
          onChange={(e) => setLoc(Number(e.target.value))}
        >
          {locs.map((l) => (
            <option key={l.id} value={l.id}>
              {l.name}
            </option>
          ))}
        </select>
      ) : null}
      <label className="mb-3 flex items-center gap-3 text-sm">预约来源
        <select className="h-9 flex-1 border border-line bg-background px-2" value={source}
          onChange={e => setSource(e.target.value)}>
          <option value="internal">内部代约</option>
          <option value="referral">顾问预约</option>
        </select>
      </label>
      <iframe
        key={loc.id}
        title="预约页预览"
        src={"/booking?family=1&loc=" + loc.id}
        className="mx-auto mb-3 block h-[520px] w-[360px] max-w-full border border-line bg-background"
      />
      <p className="mb-2 text-[12.5px] text-mute">这是发出去的页面，可以直接试。邀请链接带经办归属，只能用一次；提交后左边日历会更新。</p>
      {inviteErr ? <p className="mb-2 text-[13px] text-attention">{inviteErr}</p> : null}
      <div className={cn("mb-3 whitespace-pre-wrap break-all bg-sunk p-3 text-[13.5px] leading-relaxed")}>{url}</div>
      <Button className="w-full shadow-none" onClick={copy} disabled={!invite}>
        {invite ? "复制邀请链接" : "正在生成邀请链接…"}
      </Button>
    </div>
  );
}
