import * as React from "react";
import { Link } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { errorText, getJSON } from "@/lib/api";
import { useBoot } from "@/lib/boot";
import PageHeader from "@/shell/PageHeader";

import HandoffPanel, { type HandoffBooking } from "./booking/HandoffPanel";

type Row = Pick<HandoffBooking, "id" | "student_name" | "student_code" | "appointment_slot" |
  "status" | "source_label" | "assessor_name" | "location_name" | "account">;

const STATUS: Record<string, string> = {
  pending: "待到访",
  confirmed: "已确认",
  completed: "已完成",
  cancelled: "已取消",
};

export default function Handoff() {
  const boot = useBoot();
  const isFront = boot.user.role === "front";
  const mainOfficeId = isFront ? null : boot.user.office_id ?? null;
  const [officeId, setOfficeId] = React.useState(mainOfficeId);
  const [offices, setOffices] = React.useState<{ id: number; name: string }[]>([]);
  const [rows, setRows] = React.useState<Row[]>([]);
  const [loading, setLoading] = React.useState(true);
  const detail = React.useRef<HTMLDivElement>(null);
  const [err, setErr] = React.useState("");
  const [active, setActive] = React.useState<number | null>(null);

  React.useEffect(() => {
    if (isFront) return;
    let live = true;
    getJSON<{ locations: { id: number; name: string }[] }>("/api/locations")
      .then(({ locations }) => {
        if (!live) return;
        setOffices(locations);
        setOfficeId((current) => locations.some((office) => office.id === current) ? current : null);
      })
      .catch(() => undefined);
    return () => { live = false; };
  }, [isFront]);

  React.useEffect(() => {
    let live = true;
    setLoading(true);
    setErr("");
    setRows([]);
    setActive(null);
    const query = officeId == null ? "" : "?loc=" + officeId;
    getJSON<{ bookings: Row[] }>("/api/handoff/bookings" + query)
      .then((r) => {
        if (!live) return;
        setRows(r.bookings);
        setActive(r.bookings[0]?.id ?? null);
      })
      .catch((e) => live && setErr(errorText(e, "无法载入今日预约")))
      .finally(() => { if (live) setLoading(false); });
    return () => {
      live = false;
    };
  }, [officeId]);

  return (
    <div>
      <PageHeader
        title="今日预约"
        actions={isFront ? <Button asChild><Link to="/booking/new">新建预约</Link></Button> : undefined}
        sub={isFront ? "只处理本次预约与 Y4 账号交接" : "确认预约信息，把账号交给家长"}
      />
      {!isFront && offices.length > 1 ? (
        <label className="mb-4 inline-flex items-center gap-2 text-[13px] text-mute">
          办公室
          <select
            className="h-9 border border-rule bg-background px-2 text-ink"
            value={officeId ?? ""}
            onChange={(event) => setOfficeId(event.target.value ? Number(event.target.value) : null)}
          >
            <option value="">全部办公室</option>
            {offices.map((office) => <option key={office.id} value={office.id}>{office.name}</option>)}
          </select>
        </label>
      ) : null}
      {err ? <p className="py-4 text-[13px] text-attention">{err}</p> : null}
      <div className="grid gap-6 md:grid-cols-[minmax(0,1fr)_340px]">
        <div>
          {loading ? <p role="status" className="py-6 text-sm text-mute">正在载入今日预约…</p> : null}
          {!loading && rows.length === 0 && !err ? (
            <p className="border-t-2 border-rule py-6 text-[13.5px] text-mute">今天暂无预约</p>
          ) : null}
          {rows.map((r) => (
            <button
              key={r.id}
              type="button"
              aria-pressed={active === r.id}
              onClick={() => {
                setActive(r.id);
                if (window.matchMedia("(max-width: 767px)").matches) detail.current?.focus();
              }}
              className={
                "grid w-full grid-cols-[52px_minmax(0,1fr)_auto] items-center gap-3 border-b border-line py-3 text-left hover:bg-sunk " +
                (active === r.id ? "bg-sunk" : "")
              }
            >
              <b className="font-mono text-[14px]">{r.appointment_slot}</b>
              <span className="min-w-0">
                <b className="block truncate text-[14.5px]">{r.student_name}</b>
                <small className="block truncate text-[12px] text-mute">
                  {r.student_code} · {r.location_name} · {r.source_label}
                  {r.assessor_name ? " · " + r.assessor_name : " · 未分配测评师"}
                </small>
              </span>
              <span className="flex flex-col items-end gap-1 text-[11.5px] text-mute">
                <span>到访 {STATUS[r.status] || r.status}</span>
                <span>{r.account?.exists ? "账号已开通" : "账号未开通"}</span>
              </span>
            </button>
          ))}
        </div>
        <div ref={detail} tabIndex={-1} aria-label="预约交接" role="region" className="border-t-2 border-rule pt-3 md:sticky md:top-4 md:self-start">
          {active ? (
            <HandoffPanel bookingId={active} showScheduleLink={!isFront}
              onAccountChange={(id, account) => setRows((list) => list.map((r) => r.id === id ? { ...r, account } : r))} />
          ) : null}
          <Button
            variant="ghost"
            size="sm"
            className="mt-3 shadow-none"
            onClick={() => window.location.reload()}
          >
            刷新列表
          </Button>
        </div>
      </div>
    </div>
  );
}
