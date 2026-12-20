import * as React from "react";
import { shanghaiOfficeId } from "@/lib/offices";
import { Link, useSearchParams } from "react-router-dom";
import { CalendarClock, ChevronLeft, ChevronRight, Pencil, Send } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { errorText, getJSON, postJSON } from "@/lib/api";
import { useBoot } from "@/lib/boot";
import { cn } from "@/lib/utils";
import PageHeader from "@/shell/PageHeader";

import AssessorPanel from "./booking/AssessorPanel";
import HandoffPanel from "./booking/HandoffPanel";
import { SendPanel, SlotPanel, WeekPanel } from "./booking/Panels";
import {
  TIMES,
  timeRange,
  addDays,
  bookable,
  md,
  mondayOf,
  nextOpen,
  parseDay,
  slotKey,
  todayKey,
  updatedText,
  wdOf,
  type Loc,
  type Slot,
  type StudentHit,
  type Week,
} from "./booking/model";

type CancelledBooking = { id: number; student_name: string; appointment_time: string };

type Toast = { id: number; text: string; kind: "ok" | "error" };
function firstDayIdx(weekStart: string): number {
  const i = Math.round((parseDay(todayKey()).getTime() - parseDay(weekStart).getTime()) / 86400000);
  return i >= 0 && i <= 6 ? i : 0;
}
type Cell = { date: string; time: string };
type Change = Cell & { open: boolean };
type Paint = {
  pointerId: number;
  grid: HTMLDivElement;
  from: Cell;
  to: Cell;
  open: boolean;
  changes: Change[];
};

function readSlot(target: EventTarget | null) {
  const button = target instanceof Element ? target.closest<HTMLButtonElement>("button[data-office-slot]") : null;
  const date = button?.dataset.officeDate;
  const time = button?.dataset.officeSlot;
  return date && time ? { date, time } : null;
}

function between(value: string, a: string, b: string) {
  return a <= b ? value >= a && value <= b : value >= b && value <= a;
}

function Dots({ n, cap }: { n: number; cap: number }) {
  return (
    <>
      {Array.from({ length: cap }, (_, i) => (
        <i
          key={i}
          className={cn("size-1.5 rounded-full border-[1.3px] border-current", i < n && "bg-current")}
        />
      ))}
    </>
  );
}

export default function Booking() {
  const boot = useBoot();
  const mainOfficeId = boot.user.office_id;
  const isAdmin = boot.user.role === "admin";
  const canBook = boot.user.role === "admin" || boot.user.role === "advisor";
  const [params, setParams] = useSearchParams();
  const [showTeam, setShowTeam] = React.useState(false);
  const presetCode = params.get("student") || "";

  const [locs, setLocs] = React.useState<Loc[] | null>(null);
  const [locId, setLocId] = React.useState<number | null>(null);
  const [weekStart, setWeekStart] = React.useState(() => mondayOf(todayKey()));
  const [week, setWeek] = React.useState<Week | null>(null);
  const [ahead, setAhead] = React.useState<{ locId: number; start: string; slots: Slot[] } | null>(null);
  const [showCancelled, setShowCancelled] = React.useState(false);
  const [cancelled, setCancelled] = React.useState<CancelledBooking[]>([]);
  const [cancelledError, setCancelledError] = React.useState("");
  const [cancelledLoading, setCancelledLoading] = React.useState(false);
  const [cancelledRefresh, setCancelledRefresh] = React.useState(0);
  const [failed, setFailed] = React.useState(false);
  const [sel, setSel] = React.useState<Cell | null>(null);
  const [presetName, setPresetName] = React.useState("");
  const [send, setSend] = React.useState(false);
  const [edit, setEdit] = React.useState(false);
  const [handoffId, setHandoffId] = React.useState<number | null>(null);
  const [myAvail, setMyAvail] = React.useState(false);
  const [over, setOver] = React.useState<Record<string, boolean>>({});
  const [editNote, setEditNote] = React.useState("");
  const [dayIdx, setDayIdx] = React.useState(() => firstDayIdx(weekStart));
  const [toasts, setToasts] = React.useState<Toast[]>([]);
  const toastId = React.useRef(0);
  const paint = React.useRef<Paint | null>(null);
  const savingAvailability = React.useRef(false);
  const reqId = React.useRef(0);

  const notify = React.useCallback((text: string, kind: "ok" | "error" = "ok") => {
    const id = ++toastId.current;
    setToasts((t) => [...t, { id, text, kind }]);
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 3500);
  }, []);

  // 办公室
  React.useEffect(() => {
    getJSON<{ locations: Loc[] }>("/api/locations")
      .then((r) => {
        const locations = r.locations || [];
        setLocs(locations);
        const mainOffice = locations.find((office) => office.id === mainOfficeId);
        setLocId((cur) => cur ?? mainOffice?.id ?? shanghaiOfficeId(locations) ?? locations[0]?.id ?? null);
      })
      .catch(() => setFailed(true));
  }, [mainOfficeId]);

  const loc = locs?.find((l) => l.id === locId) || null;

  const load = React.useCallback(async () => {
    if (locId == null) return;
    const id = ++reqId.current;
    const today = todayKey();
    const nextWeek = addDays(today, 7);
    const starts = new Set([weekStart, today, nextWeek]);
    const fetchWeek = (start: string) => getJSON<Week>(`/api/bookings/week?loc=${locId}&start=${start}`);
    try {
      const weeks = new Map(await Promise.all(Array.from(starts, async (start) =>
        [start, await fetchWeek(start)] as const,
      )));
      if (id !== reqId.current) return;
      setWeek(weeks.get(weekStart)!);
      setAhead({ locId, start: today, slots: [...weeks.get(today)!.slots, ...weeks.get(nextWeek)!.slots] });
      setFailed(false);
    } catch {
      if (id === reqId.current) setFailed(true);
    }
  }, [locId, weekStart]);

  React.useEffect(() => {
    setWeek((w) => (w && w.start === weekStart && w.location.id === locId ? w : null));
    void load();
  }, [load, weekStart, locId]);

  // 每 60 秒与窗口回到前台时刷新，让预约页上的新预约不用重载就出现
  React.useEffect(() => {
    const tick = () => {
      if (!paint.current && !savingAvailability.current && !document.hidden) void load();
    };
    const t = window.setInterval(tick, 60000);
    window.addEventListener("focus", tick);
    document.addEventListener("visibilitychange", tick);
    return () => {
      window.clearInterval(t);
      window.removeEventListener("focus", tick);
      document.removeEventListener("visibilitychange", tick);
    };
  }, [load]);

  // ?student=<code>：预选这位学生
  React.useEffect(() => {
    if (!presetCode) {
      setPresetName("");
      return;
    }
    let live = true;
    getJSON<{ students: StudentHit[] }>("/api/students/search?q=" + encodeURIComponent(presetCode))
      .then((r) => {
        const hit = (r.students || []).find((s) => s.student_code === presetCode);
        if (live && hit) {
          setPresetName(hit.name);
        }
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [presetCode]);

  function clearPreset() {
    setPresetName("");
    const next = new URLSearchParams(params);
    next.delete("student");
    setParams(next, { replace: true });
  }

  const cap = week?.capacity ?? 4;
  const slotMap = React.useMemo(() => {
    const m = new Map<string, Slot>();
    week?.slots.forEach((s) => m.set(slotKey(s.date, s.time), s));
    return m;
  }, [week]);
  const days = Array.from({ length: 7 }, (_, i) => addDays(weekStart, i));
  const isOpen = (s: Slot) => over[slotKey(s.date, s.time)] ?? !s.closed;
  const selSlot = sel ? slotMap.get(slotKey(sel.date, sel.time)) || null : null;
  const today = todayKey();
  const upcoming = ahead?.locId === locId && ahead.start === today ? ahead.slots : null;
  const chips = nextOpen((upcoming ?? []).filter((slot) => slot.date > today), cap, 3);
  const openUpcoming = upcoming?.filter((s) => !s.past && !s.closed) ?? [];
  const emptyMessage = failed ? "无法读取最近时段"
    : !upcoming ? "正在读取时段…"
    : openUpcoming.length === 0 ? "未来两周暂无开放时段"
    : openUpcoming.every((s) => s.capacity === 0) ? "未来两周暂无测评师可约"
    : "未来两周暂无空位";

  function pickSlot(s: { date: string; time: string }) {
    setSend(false);
    setHandoffId(null);
    setMyAvail(false);
    setSel({ date: s.date, time: s.time });
    if (days.includes(s.date)) {
      setDayIdx(days.indexOf(s.date));
    } else {
      setWeekStart(mondayOf(s.date));
      setDayIdx((parseDay(s.date).getDay() + 6) % 7);
    }
  }

  function shiftWeek(n: number) {
    const next = addDays(weekStart, n);
    setWeekStart(next);
    setSel(null);
    setSend(false);
    setHandoffId(null);
    setMyAvail(false);
    setEditNote("");
    setDayIdx(firstDayIdx(next));
  }

  function switchOffice(id: number) {
    setLocId(id);
    setSel(null);
    setSend(false);
    setHandoffId(null);
    setMyAvail(false);
    setEditNote("");
  }

  async function sendBulk(changes: Change[]) {
    if (!loc || !changes.length || savingAvailability.current) return;
    savingAvailability.current = true;
    try {
      const r = await postJSON<{ refused?: Cell[] }>("/api/availability/bulk", { location_id: loc.id, changes });
      setEditNote(
        r.refused && r.refused.length
          ? "有预约的时段不能关闭：" + r.refused.map((x) => md(x.date) + " " + x.time).join("、")
          : "",
      );
    } catch (e) {
      notify(errorText(e, "保存失败"), "error");
    }
    await load();
    setOver({});
    savingAvailability.current = false;
  }

  function previewPaint(current: Paint, to: Cell) {
    current.to = to;
    const slots = week?.slots.filter((slot) => !slot.past
      && between(slot.date, current.from.date, to.date)
      && between(slot.time, current.from.time, to.time)
      && slot.closed === current.open) || [];
    current.changes = slots
      .filter((slot) => current.open || slot.count === 0)
      .map(({ date, time }) => ({ date, time, open: current.open }));
    setEditNote(!current.open && slots.some((slot) => slot.count > 0) ? "有预约的时段不能关闭" : "");
    setOver(Object.fromEntries(current.changes.map((change) => [slotKey(change.date, change.time), change.open])));
  }

  const stopPaint = React.useCallback(() => {
    const current = paint.current;
    if (!current) return null;
    paint.current = null;
    if (current.grid.hasPointerCapture(current.pointerId)) current.grid.releasePointerCapture(current.pointerId);
    return current;
  }, []);

  const cancelPaint = React.useCallback(() => {
    if (!stopPaint()) return;
    setOver({});
    setEditNote("");
  }, [stopPaint]);

  React.useEffect(() => {
    window.addEventListener("blur", cancelPaint);
    return () => window.removeEventListener("blur", cancelPaint);
  }, [cancelPaint]);
  React.useEffect(() => { if (!edit) cancelPaint(); }, [edit, cancelPaint]);

  function startPaint(event: React.PointerEvent<HTMLDivElement>) {
    if (!edit || event.button !== 0 || !event.isPrimary || savingAvailability.current || paint.current) return;
    const cell = readSlot(event.target);
    if (!cell) return;
    const slot = slotMap.get(slotKey(cell.date, cell.time));
    if (!slot || slot.past) return;
    const current = {
      pointerId: event.pointerId, grid: event.currentTarget,
      from: cell, to: cell, open: slot.closed, changes: [],
    };
    paint.current = current;
    event.currentTarget.setPointerCapture(event.pointerId);
    previewPaint(current, cell);
  }

  function movePaint(event: React.PointerEvent<HTMLDivElement>) {
    const current = paint.current;
    if (!current || current.pointerId !== event.pointerId) return;
    const hit = document.elementFromPoint(event.clientX, event.clientY);
    const cell = current.grid.contains(hit) ? readSlot(hit) : null;
    if (cell && (current.to.date !== cell.date || current.to.time !== cell.time)) previewPaint(current, cell);
  }

  function finishPaint(event: React.PointerEvent<HTMLDivElement>) {
    if (paint.current?.pointerId !== event.pointerId) return;
    movePaint(event);
    const current = stopPaint();
    if (current) void sendBulk(current.changes);
  }

  const paintHandlers = {
    onPointerDown: startPaint, onPointerMove: movePaint, onPointerUp: finishPaint,
    onPointerCancel: (event: React.PointerEvent<HTMLDivElement>) => {
      if (paint.current?.pointerId === event.pointerId) cancelPaint();
    },
    onLostPointerCapture: (event: React.PointerEvent<HTMLDivElement>) => {
      if (paint.current?.pointerId === event.pointerId) cancelPaint();
    },
  };

  function toggleDay(s: Slot) {
    if (!edit || s.past || savingAvailability.current) return;
    if (isOpen(s) && s.count > 0) {
      setEditNote("有预约的时段不能关闭");
      return;
    }
    setEditNote("");
    const open = !isOpen(s);
    setOver((o) => ({ ...o, [slotKey(s.date, s.time)]: open }));
    void sendBulk([{ date: s.date, time: s.time, open }]);
  }

  const multi = (locs?.length || 0) > 1;
  const sub = loc ? [loc.name, updatedText(week?.location.updated_at)].filter(Boolean).join(" · ") : "";
  const range = md(days[0]) + " – " + md(days[6]);

  React.useEffect(() => {
    if (!isAdmin || !showCancelled || locId == null) return;
    let live = true;
    setCancelledLoading(true);
    setCancelled([]);
    setCancelledError("");
    getJSON<{ bookings: CancelledBooking[] }>(
      `/api/bookings/cancelled?loc=${locId}&start=${weekStart}`,
    ).then(({ bookings }) => live && setCancelled(bookings))
      .catch((e) => live && setCancelledError(errorText(e, "无法载入已取消预约")))
      .finally(() => live && setCancelledLoading(false));
    return () => { live = false; };
  }, [isAdmin, showCancelled, locId, weekStart, cancelledRefresh]);

  const createParams = new URLSearchParams({ from: "calendar" });
  if (presetCode) createParams.set("student", presetCode);
  const actions = (
    <div className="flex flex-col items-start gap-1 md:items-end">
      <div className="flex flex-wrap gap-2">
        {canBook && <Button variant="outline" className="border-rule shadow-none" asChild>
          <a href={"/booking?" + createParams}>新建预约</a>
        </Button>}
        {isAdmin ? (
          <Button
            variant={edit ? "default" : "outline"}
            className={cn("shadow-none", !edit && "border-rule")}
            onClick={() => {
              setEdit(!edit);
              setSel(null);
              setSend(false);
              setHandoffId(null);
              setMyAvail(false);
              setEditNote("");
            }}
          >
            <Pencil />
            {edit ? "完成编辑" : "编辑开放时段"}
          </Button>
        ) : null}
        {boot.user.role === "admin" ? (
          <Button asChild variant="outline"><Link to="/calendar"><CalendarClock/> My availability</Link></Button>
        ) : boot.user.is_assessor && week && !week.location.staffed ? (
          <Button
            variant={myAvail ? "default" : "outline"}
            className={cn("shadow-none", !myAvail && "border-rule")}
            onClick={() => {
              setMyAvail(!myAvail);
              setSel(null);
              setSend(false);
              setHandoffId(null);
              setEdit(false);
            }}
          >
            <CalendarClock />
            我的可约时段
          </Button>
        ) : null}
        <Button
          className="shadow-none"
          onClick={() => {
            setSend(true);
            setSel(null);
            setEdit(false);
            setHandoffId(null);
            setMyAvail(false);
          }}
          disabled={!loc}
        >
          <Send />
          分享预约链接
        </Button>
      </div>
      <p className="text-[12px] text-mute">所有预约最早可选明天。</p>
    </div>
  );

  function teamLabel(s: Slot) {
    const names = (s.assessors || []).map(a => a.display_name);
    if (names.length > 1) return names[0] + " +" + (names.length - 1);
    return names[0] || (s.count ? "已约 " + s.count : "—");
  }

  const slotBtn = (s: Slot) => {
    const key = slotKey(s.date, s.time);
    const open = isOpen(s);
    const sCap = s.capacity ?? cap;
    const full = !bookable(s, cap) && !edit;
    const teachersUnavailable = sCap === 0 && !s.count;
    const on = sel?.date === s.date && sel?.time === s.time;
    const label = `${md(s.date)} ${timeRange(s.time)}`;
    const names = (s.assessors || []).map((a) => a.display_name).join("、");
    if (s.past)
      return (
        <button key={key} disabled aria-label={label + " 不可预约"} className="flex h-7 cursor-not-allowed items-center justify-center gap-[3px] opacity-30">
          <Dots n={s.count} cap={Math.max(s.count, sCap)} />
        </button>
      );
    if (!open)
      return (
        <button
          key={key}
          aria-label={label + " 未开放"}
          data-office-date={s.date}
          data-office-slot={s.time}
          className={cn(
            "flex h-7 items-center justify-center",
            edit
              ? "touch-none cursor-cell bg-[repeating-linear-gradient(135deg,hsl(var(--line))_0_2px,transparent_2px_6px)]"
              : "cursor-default after:h-px after:w-3 after:bg-line",
          )}
          onClick={(event) => { if (event.detail === 0) toggleDay(s); }}
        />
      );
    return (
      <button
        key={key}
        disabled={!edit && teachersUnavailable && s.count === 0}
        aria-label={teachersUnavailable ? label + " 所有老师均标记不可约"
          : `${label}，已约 ${s.count} 人，余 ${Math.max(0, sCap - s.count)}${names ? "，可约老师 " + names : ""}`}
        title={teachersUnavailable ? "所有老师均标记不可约" : names ? "可约老师：" + names : undefined}
        data-office-date={s.date}
        data-office-slot={s.time}
        className={cn(
          "flex h-7 items-center justify-center gap-[3px] transition-colors",
          on ? "bg-hl text-white" : full ? "cursor-default bg-sunk" : "bg-sunk hover:bg-ink hover:text-background",
          edit && "touch-none cursor-cell shadow-[inset_0_0_0_1.5px_hsl(var(--ink))]",
        )}
        onClick={(event) => {
          if (!edit) pickSlot(s);
          else if (event.detail === 0) toggleDay(s);
        }}
      >
        {teachersUnavailable && s.count === 0
          ? <span className="text-xs text-mute">—</span>
          : showTeam && !edit ? <span className="truncate px-1 text-xs">{teamLabel(s)}</span>
          : <Dots n={s.count} cap={Math.max(sCap, s.count)} />}
      </button>
    );
  };

  const dayDate = days[dayIdx] || days[0];

  return (
    <div>
      <PageHeader title="预约" sub={sub} actions={actions} />

      {failed && !week ? <p className="mb-3 text-attention">无法载入预约数据，请稍后刷新。</p> : null}

      {multi ? (
        <div className="mb-3.5 flex flex-wrap gap-1 bg-sunk p-1 w-fit" role="tablist">
          {locs!.map((l) => (
            <button
              key={l.id}
              role="tab"
              aria-selected={l.id === locId}
              className={cn("px-3 py-1.5 text-[13.5px] font-semibold", l.id === locId ? "bg-ink text-background" : "hover:bg-line")}
              onClick={() => switchOffice(l.id)}
            >
              {l.name}
            </button>
          ))}
        </div>
      ) : null}

      {presetName ? (
        <div className="mb-3 flex items-center gap-2.5 bg-tint px-3 py-2 text-[13.5px]">
          <span>
            正在为 <b>{presetName}</b> 找时段
          </span>
          <Button variant="outline" size="sm" className="ml-auto border-rule shadow-none" onClick={clearPreset}>
            取消
          </Button>
        </div>
      ) : null}

      <div className="grid grid-cols-1 gap-6 md:grid-cols-[minmax(0,1fr)_330px] min-[1180px]:grid-cols-[minmax(0,1fr)_372px] md:items-start">
        <div className="min-w-0">
          {isAdmin && <div className="mb-3">
            <Button size="sm" variant="outline" className="border-rule shadow-none"
              aria-expanded={showCancelled} onClick={() => setShowCancelled((visible) => !visible)}>
              {showCancelled ? "收起已取消" : "查看已取消"}
            </Button>
            {showCancelled && <div className="mt-2 border border-line p-2">
              <p className="text-[13px] text-mute">本周 · {loc?.name || "请选择办公室"}</p>
              {cancelledLoading && <p role="status">正在载入…</p>}
              {cancelledError && <p role="alert">{cancelledError}</p>}
              {!cancelledLoading && !cancelledError && !cancelled.length && <p className="text-sm">本周没有已取消的预约。</p>}
              {cancelled.map((item) => <button type="button" key={item.id}
                className="block w-full border-b border-line px-2 py-2 text-left text-sm hover:bg-sunk"
                onClick={() => {
                  setSend(false);
                  setSel(null);
                  setMyAvail(false);
                  setHandoffId(item.id);
                }}>
                {item.student_name} · {item.appointment_time.slice(0, 16).replace("T", " ")}
              </button>)}
            </div>}
          </div>}
          <div className="mb-3.5 flex flex-wrap items-center gap-2">
            <span className="text-[13px] font-semibold text-ink-2">最近可约</span>
            {chips.length === 0 ? <span className="text-[13px] text-mute">{emptyMessage}</span> : null}
            {chips.map((s) => (
              <button
                key={slotKey(s.date, s.time)}
                type="button"
                className="inline-flex items-baseline gap-1.5 bg-sunk px-[11px] py-1.5 text-[14px] font-bold hover:bg-ink hover:text-background"
                onClick={() => pickSlot(s)}
              >
                {md(s.date)} {wdOf(s.date)} {timeRange(s.time)}
                <small className="text-[12.5px] font-medium opacity-70">余 {(s.capacity ?? cap) - s.count}</small>
              </button>
            ))}
          </div>

          {edit ? (
            <div className="mb-2.5 flex flex-wrap items-center gap-2.5 bg-tint px-3 py-2 text-[13.5px]">
              <span>点按一个格子，或按住拖选一段时段。修改立刻出现在发出去的预约页上。</span>
              {editNote ? <b className="text-attention">{editNote}</b> : null}
              <Button size="sm" className="ml-auto shadow-none" onClick={() => setEdit(false)}>
                完成编辑
              </Button>
            </div>
          ) : null}

          {isAdmin && !edit && <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex gap-1 bg-sunk p-1">
              {[false, true].map(team => <button key={String(team)} aria-pressed={team === showTeam}
                className="px-3 py-1.5 aria-pressed:bg-white aria-pressed:font-semibold"
                onClick={() => setShowTeam(team)}>{team ? "老师姓名" : "预约余位"}</button>)}
            </div>
            <Link to="/team" className="font-semibold text-hl hover:underline">团队排班 ↗</Link>
            {week && <span className="text-mute">{week.location.staffed ? "按团队开放时段计算余位" : "沿用办公室日历"}</span>}
          </div>}
          <div className="mb-2 flex items-center gap-2">
            <Button variant="outline" size="sm" className="border-rule px-2 shadow-none" aria-label="上一周" onClick={() => shiftWeek(-7)}>
              <ChevronLeft />
            </Button>
            <b className="text-[15px]">{range}</b>
            <Button variant="outline" size="sm" className="border-rule px-2 shadow-none" aria-label="下一周" onClick={() => shiftWeek(7)}>
              <ChevronRight />
            </Button>
            <span role="status" className="text-[12.5px] text-mute">
              {!loc
                ? "正在读取办公室…"
                : !week
                  ? "正在载入 " + loc.name + " · " + range + "…"
                  : ""}
            </span>
            {showTeam && !edit ? <span className="ml-auto hidden text-xs text-mute md:block">选择时段查看可接待人员和预约</span> :
            <span className="ml-auto hidden items-center gap-2.5 text-[12.5px] text-mute md:flex">
              <span className="inline-flex items-center gap-1 text-ink">
                <Dots n={0} cap={1} />
                <span className="text-mute">空位</span>
              </span>
              <span className="inline-flex items-center gap-1 text-ink">
                <Dots n={1} cap={1} />
                <span className="text-mute">已约</span>
              </span>
            </span>}
          </div>

          {!week ? (
            <Skeleton className="h-[420px] w-full" />
          ) : (
            <>
              <div className="hidden select-none grid-cols-[86px_repeat(7,minmax(0,1fr))] gap-0.5 md:grid" {...paintHandlers}>
                <span />
                {days.map((d) => (
                  <div key={d} className="mb-0.5 border-b border-rule px-0.5 pb-1.5 pt-1 text-[12.5px] leading-tight text-mute">
                    {wdOf(d)}
                    <b className={cn("block text-[19px] font-bold tracking-tight", d === today ? "text-hl" : "text-ink")}>
                      {parseDay(d).getDate()}
                    </b>
                  </div>
                ))}
                {TIMES.map((t) => (
                  <React.Fragment key={t}>
                    <span className="flex items-center text-[12px] font-medium text-mute tabular-nums">{timeRange(t)}</span>
                    {days.map((d) => {
                      const s = slotMap.get(slotKey(d, t));
                      return s ? slotBtn(s) : <span key={d} />;
                    })}
                  </React.Fragment>
                ))}
              </div>

              <div className="md:hidden">
                <div className="mb-2.5 grid grid-cols-7 gap-[3px]">
                  {days.map((d, i) => (
                    <button
                      key={d}
                      type="button"
                      className={cn(
                        "py-[5px] text-center text-[11.5px] leading-tight",
                        i === dayIdx ? "bg-ink text-background" : "text-mute hover:bg-sunk",
                      )}
                      onClick={() => {
                        setDayIdx(i);
                        setSel(null);
                      }}
                    >
                      {wdOf(d).slice(1)}
                      <b className={cn("block text-[15px]", i === dayIdx ? "text-inherit" : "text-ink")}>{parseDay(d).getDate()}</b>
                    </button>
                  ))}
                </div>
                <div className="grid grid-cols-2 gap-1" {...paintHandlers}>
                  {TIMES.map((t) => {
                    const s = slotMap.get(slotKey(dayDate, t));
                    if (!s) return null;
                    const open = isOpen(s);
                    const sCap = s.capacity ?? cap;
                    const left = sCap - s.count;
                    const on = sel?.date === s.date && sel?.time === s.time;
                    const dis = s.past || (!edit && (!open || (left <= 0 && s.count === 0)));
                    return (
                      <button
                        key={t}
                        type="button"
                        disabled={dis && !(edit && !s.past)}
                        data-office-date={s.date}
                        data-office-slot={s.time}
                        className={cn(
                          "flex h-[46px] flex-col items-center justify-center text-[13px] font-semibold leading-tight shadow-[inset_0_0_0_1px_hsl(var(--line))] disabled:opacity-30",
                          edit && "touch-none",
                          on && "bg-ink text-background",
                          !open && "bg-[repeating-linear-gradient(135deg,hsl(var(--line))_0_2px,transparent_2px_6px)] shadow-none",
                        )}
                        onClick={(event) => {
                          if (!edit) pickSlot(s);
                          else if (event.detail === 0) toggleDay(s);
                        }}
                      >
                        {timeRange(t)}
                        <small className="max-w-full truncate text-[11.5px] font-normal opacity-70">{!open ? "未开放" : showTeam && !edit ? teamLabel(s) : sCap === 0 ? "老师均不可约" : "余 " + Math.max(0, left)}</small>
                      </button>
                    );
                  })}
                </div>
              </div>
            </>
          )}
        </div>

        <aside
          className={cn(
            "md:sticky md:top-4",
            (selSlot || send || handoffId || myAvail) &&
              "max-md:fixed max-md:inset-x-0 max-md:bottom-0 max-md:z-40 max-md:max-h-[72vh] max-md:overflow-auto max-md:bg-background max-md:p-4 max-md:shadow-[0_-14px_34px_-14px_rgba(0,0,0,.4)]",
          )}
        >
          {send && loc && locs ? (
            <SendPanel locs={locs} loc={loc} setLoc={(id) => setLocId(id)} onClose={() => setSend(false)} notify={notify} />
          ) : handoffId ? (
            <HandoffPanel bookingId={handoffId} onClose={() => setHandoffId(null)}
              onBookingChange={(deleted) => {
                if (deleted) {
                  setHandoffId(null);
                  notify("预约记录已永久删除");
                }
                setCancelledRefresh((value) => value + 1);
                void load();
              }} />
          ) : myAvail ? (
            <AssessorPanel onClose={() => setMyAvail(false)} onSaved={() => void load()} />
          ) : selSlot && loc ? (
            <SlotPanel
              slot={selSlot}
              cap={cap}
              loc={loc}
              bookingHref={canBook && selSlot.date > today && bookable(selSlot, cap)
                ? "/booking?" + new URLSearchParams({
                  ...Object.fromEntries(createParams), loc: String(loc.id),
                  date: selSlot.date, time: selSlot.time,
                })
                : null}
              onClose={() => setSel(null)}
            />
          ) : week && loc ? (
            <WeekPanel
              slots={week.slots}
              cap={cap}
              locName={loc.name}
              onJump={(s) => {
                setHandoffId(null);
                setMyAvail(false);
                setSel({ date: s.date, time: s.time });
              }}
              onOpenBooking={(id) => {
                setSel(null);
                setSend(false);
                setMyAvail(false);
                setHandoffId(id);
              }}
            />
          ) : null}
        </aside>
      </div>

      <div className="fixed bottom-4 left-4 right-4 z-[60] flex flex-col gap-2 sm:right-auto sm:max-w-sm" aria-live="polite">
        {toasts.map((t) => (
          <div
            key={t.id}
            role="status"
            className={cn(
              "flex items-center gap-3 border bg-background px-4 py-3 text-sm",
              t.kind === "error" ? "border-attention text-attention" : "border-rule",
            )}
          >
            <span className="flex-1">{t.text}</span>

          </div>
        ))}
      </div>
    </div>
  );
}
