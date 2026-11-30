import * as React from "react";
import { ApiError, errorText, getJSON } from "@/lib/api";
import { useBoot } from "@/lib/boot";
import { addDays, md, parseDay, wdOf, type Loc, type StudentHit } from "./model";
import { searchBookingStudents, useStaffBooking, type StaffReceipt } from "./staffBookingApi";
import "./staff-booking.css";

type Options = { locations: Loc[]; today: string; last: string };
type SlotChoice = { time_slot: string; is_available: boolean; is_open: boolean; past: boolean };

const centerName = (name: string) => ["上海", "北京", "深圳"].includes(name) ? name + "中心" : name;

function CalendarMonth({ month, months, dates, day, onMonth, onDay }: {
  month: string;
  months: string[];
  dates: string[];
  day: string;
  onMonth: (month: string) => void;
  onDay: (day: string) => void;
}) {
  const first = parseDay(month + "-01");
  const offset = (first.getDay() + 6) % 7;
  const count = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate();
  const index = months.indexOf(month);
  return (
    <details className="bk-more">
      <summary>完整日历</summary>
      <div className="bk-month-nav">
        <button type="button" aria-label="上个月" disabled={index <= 0} onClick={() => onMonth(months[index - 1])}>‹</button>
        <b aria-live="polite">{first.getFullYear()}年{first.getMonth() + 1}月</b>
        <button type="button" aria-label="下个月" disabled={index >= months.length - 1} onClick={() => onMonth(months[index + 1])}>›</button>
      </div>
      <div className="bk-month-grid">
        {["一", "二", "三", "四", "五", "六", "日"].map((weekday) => <span className="bk-dow" key={weekday}>{weekday}</span>)}
        {Array.from({ length: offset }, (_, i) => <span key={"gap-" + i} />)}
        {Array.from({ length: count }, (_, i) => {
          const date = addDays(month + "-01", i);
          return <button key={date} type="button" className={"bk-mcell" + (date === day ? " is-on" : "")}
            aria-label={md(date) + " " + wdOf(date)} aria-pressed={date === day}
            disabled={!dates.includes(date)} onClick={() => onDay(date)}>{i + 1}</button>;
        })}
      </div>
    </details>
  );
}

export default function StaffBooking() {
  const { user } = useBoot();
  const params = new URLSearchParams(window.location.search);
  const front = user.role === "front";
  const studentCode = front ? "" : params.get("student") || "";
  const origin = params.get("from");
  const back = front ? "/app/handoff" : origin === "student" && studentCode
    ? "/app/students/" + encodeURIComponent(studentCode) : origin === "calendar" ? "/app/booking" : "";
  const [options, setOptions] = React.useState<Options | null>(null);
  const [office, setOffice] = React.useState<number | null>(null);
  const [day, setDay] = React.useState("");
  const [month, setMonth] = React.useState("");
  const [time, setTime] = React.useState("");
  const [slots, setSlots] = React.useState<SlotChoice[]>([]);
  const [loadingSlots, setLoadingSlots] = React.useState(false);
  const [slotError, setSlotError] = React.useState("");
  const [refresh, setRefresh] = React.useState(0);
  const [name, setName] = React.useState("");
  const [linkedCode, setLinkedCode] = React.useState(studentCode);
  const [linkedStudent, setLinkedStudent] = React.useState<StudentHit | null>(null);
  const [studentError, setStudentError] = React.useState("");
  const [pageError, setPageError] = React.useState("");
  const [error, setError] = React.useState("");
  const [busy, setBusy] = React.useState(false);
  const [receipt, setReceipt] = React.useState<StaffReceipt | null>(null);
  const [copy, setCopy] = React.useState("");
  const title = React.useRef<HTMLHeadingElement>(null);
  const studentInput = React.useRef<HTMLInputElement>(null);
  const submitBooking = useStaffBooking();

  React.useEffect(() => {
    let live = true;
    getJSON<Options>("/api/bookings/staff/options").then((result) => {
      if (!live) return;
      setOptions(result);
      setDay(result.today);
      setMonth(result.today.slice(0, 7));
    }).catch((e) => live && setPageError(errorText(e, "无法载入预约页面")));
    return () => { live = false; };
  }, []);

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
    if (!linkedCode) return;
    let live = true;
    searchBookingStudents(linkedCode).then(({ students }) => {
      if (!live) return;
      const student = students.find((item) => item.student_code === linkedCode);
      if (student) setLinkedStudent(student);
      else setStudentError("无法关联该学生，请返回学生档案后重试。");
    }).catch(() => {
      if (live) setStudentError("无法载入学生信息，请刷新重试。");
    });
    return () => { live = false; };
  }, [linkedCode]);

  const selectTime = (next: string) => { setTime(next); setError(""); };
  const officeName = centerName(options?.locations.find((item) => item.id === office)?.name || "");
  const selectDay = (value: string) => {
    setDay(value);
    setMonth(value.slice(0, 7));
    selectTime("");
  };
  const studentName = linkedCode ? linkedStudent?.name : name.trim();
  const canSubmit = Boolean(office && day && time && studentName && !busy && !loadingSlots && !slotError);

  async function confirm(event: React.FormEvent) {
    event.preventDefault();
    if (!canSubmit || !office) return;
    setBusy(true);
    setError("");
    try {
      const result = await submitBooking({
        location_id: office, appointment_time: day + "T" + time + ":00",
        ...(linkedCode ? { student_code: linkedCode } : { new_name: name.trim() }),
      });
      setReceipt(result);
      window.scrollTo(0, 0);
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
    const text = `${booking.student_name} · ${booking.appointment_date} ${booking.appointment_slot}（北京时间） · ${centerName(booking.location_name)} · 预约编号 ${receipt.booking_id}`;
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
    setLinkedCode("");
    setLinkedStudent(null);
    setStudentError("");
    selectTime("");
    setCopy("");
    requestAnimationFrame(() => studentInput.current?.focus());
  }

  const dates: string[] = [];
  if (options) {
    for (let value = options.today; value <= options.last; value = addDays(value, 1)) dates.push(value);
  }
  const weekStart = Math.floor(Math.max(0, dates.indexOf(day)) / 7) * 7;
  const months = [...new Set(dates.map((date) => date.slice(0, 7)))];
  const familyUrl = "/booking?family=1" + (office ? "&loc=" + office : "");

  return (
    <div className="staff-booking">
      <header className="py-top">
        <div className="py-top-in">
          <img src="/branding/logo_inline.png" alt="凭远教育" />
          <nav className="nav-end" aria-label="预约中心">
            <span aria-current="page">员工预约</span>
            <a href={familyUrl}>家长预约页</a>
          </nav>
        </div>
      </header>
      <main className={"staff-booking-main" + (receipt ? " staff-receipt-main" : "")}>
        {receipt ? (
          <section className="bk-receipt">
            <h1 ref={title} tabIndex={-1}>{receipt.booking.status === "cancelled" ? "预约已取消" : "预约已确认"}</h1>
            <p className="bk-rec-sub"><span>到访时间 · 北京时间</span><strong>{receipt.booking.appointment_date} · {receipt.booking.appointment_slot}</strong></p>
            <dl className="bk-rec-list">
              <div><dt>学生</dt><dd>{receipt.booking.student_name}</dd></div>
              <div><dt>办公室</dt><dd>{centerName(receipt.booking.location_name)}</dd></div>
              <div><dt>预约编号</dt><dd>{receipt.booking_id}</dd></div>
            </dl>
            <div className="bk-receipt-actions">
              {receipt.booking.status !== "cancelled" && <button className="btn-cta" type="button" onClick={() => void copyReceipt()}>复制到访信息</button>}
              <button className="btn-soft" type="button" onClick={reset}>再预约一位</button>
              {back && <a className="btn-soft" href={back}>返回{front ? "今日预约" : origin === "student" ? "学生档案" : "预约日历"}</a>}
            </div>
            <p className="bk-help" role="status">{copy}</p>
            {front && receipt.booking.appointment_date !== options?.today && <p className="bk-help">到访当天可在「今日预约」办理 Y4 账号交接。</p>}
          </section>
        ) : (
          <>
            <header className="bk-hero staff-hero">
              {back && <a className="staff-booking-back" href={back}>返回{front ? "今日预约" : origin === "student" ? "学生档案" : "预约日历"}</a>}
              <h1 ref={title} tabIndex={-1}>预约 Y4 测评</h1>
            </header>
            {pageError ? <p className="bk-error" role="alert">{pageError}</p> : !options ? <p role="status">正在载入预约…</p>
              : !options.locations.length ? <p className="bk-error" role="alert">当前账号没有可预约的办公室，请联系管理员。</p>
              : (
                <form className="staff-booking-grid" onSubmit={(event) => void confirm(event)}>
                  <div className="bk-sheet staff-schedule">
                    <fieldset disabled={busy}>
                      <legend className="details-title booking-dates-title">选择办公室</legend>
                      <div className="bk-campus-bar">
                        {options.locations.map((item) => <button type="button" key={item.id}
                          className={"bk-campus-opt" + (office === item.id ? " is-on" : "")}
                          aria-label={centerName(item.name)} aria-pressed={office === item.id}
                          onClick={() => { if (office !== item.id) { setOffice(item.id); selectTime(""); } }}>
                          <strong>{centerName(item.name)}</strong>
                        </button>)}
                      </div>
                    </fieldset>
                    <fieldset disabled={busy}>
                      <legend className="details-title booking-dates-title">选择日期</legend>
                      <div className="bk-strip" aria-label="近期日期">
                        {dates.slice(weekStart, weekStart + 7).map((value) => <button type="button" key={value}
                          className={"bk-dcell" + (value === day ? " is-on" : "")}
                          aria-label={md(value) + " " + wdOf(value)} aria-pressed={value === day} onClick={() => selectDay(value)}>
                          <small>{value === options.today ? "今天" : value === dates[1] ? "明天" : wdOf(value)}</small><strong>{parseDay(value).getDate()}</strong>
                        </button>)}
                      </div>
                      {month && <CalendarMonth month={month} months={months} dates={dates} day={day}
                        onMonth={setMonth} onDay={selectDay} />}
                    </fieldset>
                    <fieldset disabled={busy}>
                      <legend className="details-title booking-dates-title">选择时段</legend>
                      {!office ? <p className="bk-help">请选择办公室后查看时段。</p> : loadingSlots ? <p className="bk-help" role="status">正在载入时段…</p> : null}
                      {slotError && <p className="bk-error" role="alert">{slotError} <button type="button" className="staff-link" onClick={() => setRefresh((n) => n + 1)}>重试</button></p>}
                      {slots.length > 0 && !slots.some((slot) => slot.is_available) && <p className="bk-empty">当天暂无可约时段，请选择其他日期。</p>}
                      <div className="bk-period-row">
                        {[{ label: "上午", test: (value: string) => value < "12:00" }, {
                          label: "下午", test: (value: string) => value >= "12:00",
                        }].map(({ label, test }) => {
                          const matches = slots.filter((slot) => test(slot.time_slot));
                          return matches.length > 0 && <div key={label}>
                            <div className="bk-period-ttl">{label}</div>
                            <div className="bk-times">
                              {matches.map((slot) => {
                                const reason = slot.past ? "已过" : slot.is_open ? "已满" : "未开放";
                                return <button key={slot.time_slot} type="button"
                                  className={"bk-tbtn" + (slot.time_slot === time ? " is-on" : "")}
                                  aria-label={slot.is_available ? slot.time_slot : slot.time_slot + "，" + reason}
                                  title={slot.is_available ? undefined : reason} aria-pressed={slot.time_slot === time}
                                  disabled={!slot.is_available} onClick={() => selectTime(slot.time_slot)}>
                                  {slot.time_slot}{!slot.is_available && <small aria-hidden="true">{reason}</small>}
                                </button>;
                              })}
                            </div>
                          </div>;
                        })}
                      </div>
                    </fieldset>
                  </div>
                  <div className="staff-booking-review">
                    <fieldset className="staff-student" disabled={busy}>
                      <legend className="details-title booking-dates-title">学生信息</legend>
                      {linkedCode ? (
                        studentError ? <p className="bk-error" role="alert">{studentError}</p>
                          : linkedStudent ? <div className="staff-selected-student">
                            <strong>{linkedStudent.name}</strong>
                            <p>{linkedStudent.student_code}{linkedStudent.school ? " · " + linkedStudent.school : ""}</p>
                          </div> : <p className="bk-help" role="status">正在载入学生信息…</p>
                      ) : (
                        <label className="bk-field">学生姓名
                          <input className="inp" ref={studentInput} value={name} onChange={(e) => setName(e.target.value)} maxLength={100} required />
                        </label>
                      )}
                    </fieldset>
                    <section className="ticket staff-ticket" aria-labelledby="staff-summary-heading">
                      <h2 className="ticket-head" id="staff-summary-heading">本次预约</h2>
                      <dl>
                        <dt>办公室</dt><dd>{officeName || "待选择"}</dd>
                        <dt>日期</dt><dd>{day ? md(day) + " " + wdOf(day) : "待选择"}</dd>
                        <dt>时段</dt><dd>{time || "待选择"}</dd>
                      </dl>
                      {error && <p className="bk-error" role="alert">{error}</p>}
                      <button className="btn-cta" disabled={!canSubmit}>{busy ? "正在确认…" : "确认预约"}</button>
                      <p className="bk-help">北京时间（UTC+8）</p>
                    </section>
                  </div>
                </form>
              )}
          </>
        )}
      </main>
    </div>
  );
}
