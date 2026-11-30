import * as React from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ApiError, errorText, getJSON } from "@/lib/api";
import { useBoot } from "@/lib/boot";
import { addDays, md, wdOf, type Loc, type StudentHit } from "./model";
import { searchBookingStudents, useStaffBooking, type StaffReceipt } from "./staffBookingApi";
import "./staff-booking.css";

type Options = { locations: Loc[]; today: string; last: string };
type SlotChoice = { time_slot: string; is_available: boolean; is_open: boolean; past: boolean };

export default function StaffBooking() {
  const { user } = useBoot();
  const [params] = useSearchParams();
  const front = user.role === "front";
  const studentCode = front ? "" : params.get("student") || "";
  const origin = params.get("from");
  const back = front ? "/handoff" : origin === "student" && studentCode
    ? "/students/" + encodeURIComponent(studentCode) : origin === "calendar" ? "/booking" : "";
  const preferredLocation = Number(params.get("loc")) || user.office_id;
  const [options, setOptions] = React.useState<Options | null>(null);
  const [office, setOffice] = React.useState<number | null>(null);
  const [day, setDay] = React.useState("");
  const [time, setTime] = React.useState("");
  const [slots, setSlots] = React.useState<SlotChoice[]>([]);
  const [loadingSlots, setLoadingSlots] = React.useState(false);
  const [slotError, setSlotError] = React.useState("");
  const [refresh, setRefresh] = React.useState(0);
  const [newStudent, setNewStudent] = React.useState(front);
  const [name, setName] = React.useState("");
  const [query, setQuery] = React.useState(studentCode);
  const [picked, setPicked] = React.useState<StudentHit | null>(null);
  const [hits, setHits] = React.useState<StudentHit[]>([]);
  const [searching, setSearching] = React.useState(false);
  const [searchError, setSearchError] = React.useState("");
  const [pageError, setPageError] = React.useState("");
  const [error, setError] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [receipt, setReceipt] = React.useState<StaffReceipt | null>(null);
  const [copy, setCopy] = React.useState("");
  const title = React.useRef<HTMLHeadingElement>(null);
  const submitBooking = useStaffBooking();

  React.useEffect(() => {
    let live = true;
    getJSON<Options>("/api/bookings/staff/options").then((result) => {
      if (!live) return;
      setOptions(result);
      const preferred = result.locations.find((item) => item.id === preferredLocation);
      setOffice(front ? (result.locations.length === 1 ? result.locations[0].id : null)
        : preferred?.id ?? result.locations[0]?.id ?? null);
      setDay(result.today);
    }).catch((e) => live && setPageError(errorText(e, "无法载入预约页面")));
    return () => { live = false; };
  }, [front, preferredLocation]);

  React.useEffect(() => {
    if (!office || !day || receipt) return;
    let live = true;
    setLoadingSlots(true);
    setSlots([]);
    setSlotError("");
    const qs = new URLSearchParams({ loc: String(office), date: day });
    getJSON<{ slots: SlotChoice[] }>("/api/bookings/staff/options?" + qs)
      .then((result) => live && setSlots(result.slots))
      .catch((e) => live && setSlotError(errorText(e, "无法载入时段")))
      .finally(() => live && setLoadingSlots(false));
    return () => { live = false; };
  }, [office, day, refresh, receipt]);

  React.useEffect(() => {
    const q = query.trim();
    if (front || newStudent || !q || picked) {
      setSearching(false);
      setHits([]);
      return;
    }
    let live = true;
    setSearching(true);
    setSearchError("");
    setHits([]);
    const timer = window.setTimeout(() => {
      searchBookingStudents(q).then(({ students }) => {
        if (!live) return;
        const exact = students.find((student) => student.student_code === q && q === studentCode);
        if (exact) setPicked(exact);
        else setHits(students);
      }).catch(() => live && setSearchError("暂时无法搜索学生，请重试。"))
        .finally(() => live && setSearching(false));
    }, 180);
    return () => { live = false; window.clearTimeout(timer); };
  }, [front, newStudent, query, picked, studentCode]);

  const selectTime = (next: string) => { setTime(next); setError(""); };
  const officeName = options?.locations.find((item) => item.id === office)?.name || "";
  const studentName = newStudent ? name.trim() : picked?.name;
  const canSubmit = Boolean(office && day && time && studentName && !busy && !loadingSlots && !slotError);

  async function confirm(event: React.FormEvent) {
    event.preventDefault();
    if (!canSubmit || !office) return;
    setBusy(true);
    setError("");
    try {
      const result = await submitBooking({
        location_id: office, appointment_time: day + "T" + time + ":00",
        ...(newStudent ? { new_name: name.trim() } : { student_code: picked?.student_code }),
      });
      setReceipt(result);
      requestAnimationFrame(() => title.current?.focus());
    } catch (e) {
      setError(errorText(e, "预约失败，请重试"));
      if (e instanceof ApiError && e.status === 409) {
        setTime("");
        setRefresh((prev) => prev + 1);
      }
    } finally {
      setBusy(false);
    }
  }

  async function copyReceipt() {
    if (!receipt) return;
    const booking = receipt.booking;
    const text = `${booking.student_name} · ${booking.appointment_date} ${booking.appointment_slot}（北京时间） · ${booking.location_name} · 预约编号 ${receipt.booking_id}`;
    try {
      await navigator.clipboard.writeText(text);
      setCopy("已复制到访信息");
    } catch {
      setCopy(text);
    }
  }

  function reset() {
    setReceipt(null);
    setName("");
    setQuery(studentCode);
    setPicked(null);
    selectTime("");
    setCopy("");
    requestAnimationFrame(() => title.current?.focus());
  }

  const dates = options && day ? Array.from({ length: 7 }, (_, i) =>
    addDays(day > addDays(options.today, 6) ? day : options.today, i))
    .filter((value) => value <= options.last) : [];

  return (
    <div className="staff-booking">
      <header className="staff-booking-top">
        <strong>凭远教育 <span>Profiling · 员工预约</span></strong>
        <span>{user.display_name || user.role_label}</span>
      </header>
      <main className="staff-booking-main">
        {back && <Link className="staff-booking-back" to={back}>返回{front ? "今日预约" : origin === "student" ? "学生档案" : "预约日历"}</Link>}
        <h1 ref={title} tabIndex={-1}>{receipt ? receipt.booking.status === "cancelled" ? "预约已取消" : "预约已确认" : "员工预约"}</h1>
        {receipt ? (
          <section className="staff-booking-receipt">
            <dl>
              <div><dt>学生</dt><dd>{receipt.booking.student_name}</dd></div>
              <div><dt>办公室</dt><dd>{receipt.booking.location_name}</dd></div>
              <div><dt>到访时间</dt><dd>{receipt.booking.appointment_date} {receipt.booking.appointment_slot}</dd></div>
              <div><dt>预约编号</dt><dd>{receipt.booking_id}</dd></div>
            </dl>
            <div className="staff-booking-actions">
              {receipt.booking.status !== "cancelled" && <button className="staff-primary" type="button" onClick={() => void copyReceipt()}>复制到访信息</button>}
              <button type="button" onClick={reset}>再约一位</button>
              {front && receipt.booking.appointment_date === options?.today &&
                <Link to="/handoff">查看今日交接</Link>}
            </div>
            <p role="status">{copy}</p>
            {front && receipt.booking.appointment_date !== options?.today && <p>到访当天可在「今日预约」办理 Y4 账号交接。</p>}
          </section>
        ) : pageError ? <p role="alert">{pageError}</p> : !options ? <p role="status">正在载入预约…</p>
          : !options.locations.length ? <p role="alert">当前账号没有可预约的办公室，请联系管理员。</p>
          : (
            <form className="staff-booking-grid" onSubmit={(event) => void confirm(event)}>
              <div>
                <fieldset disabled={busy}>
                  <legend>办公室与日期</legend>
                  {front && options.locations.length === 1 ? <p>{officeName}</p> : (
                    <label>办公室
                      <select value={office ?? ""} onChange={(e) => { setOffice(Number(e.target.value) || null); selectTime(""); }}>
                        {!office && <option value="">请选择办公室</option>}
                        {options.locations.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
                      </select>
                    </label>
                  )}
                  <div className="staff-booking-days" aria-label="近期日期">
                    {dates.map((value) => <button type="button" key={value} aria-pressed={value === day}
                      onClick={() => { setDay(value); selectTime(""); }}>{md(value)}<small>{value === options.today ? "今天" : wdOf(value)}</small></button>)}
                  </div>
                  <label>选择其他日期
                    <input type="date" min={options.today} max={options.last} value={day}
                      onChange={(e) => { if (e.target.value) { setDay(e.target.value); selectTime(""); } }} />
                  </label>
                  <h2>时段</h2>
                  {!office ? <p>请选择办公室。</p> : loadingSlots ? <p role="status">正在载入时段…</p> : null}
                  {slotError && <p role="alert">{slotError} <button type="button" onClick={() => setRefresh((n) => n + 1)}>重试</button></p>}
                  {slots.length > 0 && !slots.some((slot) => slot.is_available) && <p>当天暂无可约时段，请选择其他日期。</p>}
                  <div className="staff-booking-times">
                    {slots.map((slot) => <button key={slot.time_slot} type="button" aria-pressed={slot.time_slot === time}
                      disabled={!slot.is_available} onClick={() => selectTime(slot.time_slot)}>
                      {slot.time_slot}{!slot.is_available && <small>{slot.past ? "已过" : slot.is_open ? "已满" : "未开放"}</small>}
                    </button>)}
                  </div>
                </fieldset>
                <fieldset disabled={busy}>
                  <legend>学生信息</legend>
                  {!front && <div className="staff-booking-actions">
                    <label className="staff-radio"><input type="radio" name="student-kind" checked={!newStudent} onChange={() => setNewStudent(false)} />已有学生</label>
                    <label className="staff-radio"><input type="radio" name="student-kind" checked={newStudent} onChange={() => setNewStudent(true)} />新学生</label>
                  </div>}
                  {newStudent ? <>
                    <label>学生姓名<input value={name} onChange={(e) => setName(e.target.value)} maxLength={100} required /></label>
                    {front && <p>已有档案的学生，由导师从学生档案发起预约。</p>}
                  </> : <>
                    <label>姓名或学生编号<input autoComplete="off" value={picked ? picked.name : query}
                      onChange={(e) => { setPicked(null); setQuery(e.target.value); }} /></label>
                    {picked && <p>已选 {picked.name} · {picked.student_code}{picked.school ? " · " + picked.school : ""}</p>}
                    {searching && <p role="status">正在查找学生…</p>}
                    {searchError && <p role="alert">{searchError}</p>}
                    {hits.map((hit) => <button type="button" className="staff-hit" key={hit.student_code} onClick={() => setPicked(hit)}>
                      {hit.name} · {hit.student_code}{hit.school ? " · " + hit.school : ""}
                    </button>)}
                    {!picked && query.trim() && !searching && !searchError && !hits.length && <p>未找到可预约的学生。请核对编号，或选择「新学生」。</p>}
                  </>}
                </fieldset>
              </div>
              <aside className="staff-booking-summary">
                <h2>预约确认</h2>
                <dl>
                  <div><dt>办公室</dt><dd>{officeName || "待选择"}</dd></div>
                  <div><dt>日期</dt><dd>{day || "待选择"}</dd></div>
                  <div><dt>时段</dt><dd>{time || "待选择"}</dd></div>
                  <div><dt>学生</dt><dd>{studentName || "待填写"}</dd></div>
                </dl>
                {error && <p role="alert">{error}</p>}
                <button className="staff-primary" disabled={!canSubmit}>{busy ? "正在确认…" : "确认预约"}</button>
              </aside>
            </form>
          )}
      </main>
      <footer className="staff-booking-top">预约时间为北京时间（UTC+8）</footer>
    </div>
  );
}
