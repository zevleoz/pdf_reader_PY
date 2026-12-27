import { useEffect, useRef, useState, type ReactNode } from "react";
import { ArrowRight, CalendarDays, Check, ChevronDown, ChevronLeft, ChevronRight, Clock3,
  Copy, LockKeyhole, LogOut, MapPin, Plus, Sun, Sunrise, Undo2, X } from "lucide-react";
import { errorText, getJSON, putJSON } from "@/lib/api";
import { logout, useBoot } from "@/lib/boot";
import { addDays, md, parseDay, slotKey, timeRange, wdOf } from "./booking/model";
import Harvest from "./Harvest";
import { PasswordForm } from "./Settings";
import { Dialog, DialogTrigger, DialogContent, DialogTitle } from "@/components/ui/dialog";
import "./calendar.css";
import Training from "@/training/Training";
import { HomeChoice } from "./Learning";
import { NavLink, useLocation } from "react-router-dom";

export type CalendarData = {
  interval: number;
  today: string; days: number; revision: number; office_id: number | null;
  offices: { id: number; name: string }[];
  slots: string[]; availability: string[]; closures: Record<number, string[]>;
  meetings: { slot: string; blocks: string[]; student: string; office: string }[];
};
type Draft = {interval:number; office: number; days: number; selected: Set<string>};
type Changes = Pick<CalendarData, "interval" | "office_id" | "days" | "availability" | "today" | "revision">;
const endpoint = "/api/institute/calendar";
const periods = [7, 14, 21, 29];
const dayName = (s: string) => (parseDay(s).getMonth()+1) + "月" + parseDay(s).getDate() + "日";
const minutes = (s: string) => Number(s.slice(0,2))*60 + Number(s.slice(3));
const clock = (m: number) => String(Math.floor(m/60)).padStart(2,"0") + (m%60 ? ":30" : ":00");
const period = (n: number) => n === 29 ? "29 天" : n/7 + " 周";
const initialOffice = (d:CalendarData) => d.offices.find(o => o.id === d.office_id)?.id ?? d.offices[0]?.id ?? 0;
const toDraft = (d: CalendarData) => ({
  office: initialOffice(d),
  interval:d.interval, days: d.days, selected: new Set(d.availability),
});

export default function Calendar() {
  const {user,learning} = useBoot();
  const locked = learning?.handbook === false;
  const {pathname,search} = useLocation();
  const page = pathname.startsWith("/handbook") ? "handbook" : pathname.startsWith("/journey") ? "journey" : "calendar";
  const training = page !== "calendar";
  const [visited, setVisited] = useState(training);
  useEffect(() => {
    if (training) setVisited(true);
    document.title = ({handbook:"L1 手册",journey:"L2 成长之路",calendar:"My availability"})[page] + " · 麦田 Family Institute";
    window.scrollTo(0,0);
  }, [page,search,training]);
  const [data,setData] = useState<CalendarData>();
  const [error,setError] = useState("");
  useEffect(() => {
    if (locked) return;
    let live = true;
    getJSON<CalendarData>(endpoint).then(d => { if(live) setData(d); })
      .catch(e => { if(live) setError(errorText(e)); });
    return () => { live = false; };
  }, [locked]);
  const exit = <>{user.role==="admin" && <a className="mt-back" href="/app/institute">研究院总览</a>}<button aria-label="退出登录" title="退出登录" onClick={() => logout()}><LogOut size={17}/></button></>;
  const navigation = <nav className="fi-nav mt-wrap" aria-label="研究院工作区">
    <NavLink to="/handbook">L1 手册</NavLink>
    {locked ? <>
      <span aria-disabled="true"><LockKeyhole size={14}/>My availability</span>
      <span aria-disabled="true"><LockKeyhole size={14}/>L2 成长之路</span>
    </> : <>
      <NavLink to="/calendar">My availability</NavLink>
      <NavLink to="/journey">L2 成长之路</NavLink>
    </>}
    {learning?.handbook && <HomeChoice learning={learning}/>}
  </nav>;
  return <div className="mt-calendar">
    <Brand level={user.role_label} name={user.display_name}>{exit}</Brand>
    {navigation}
    {(visited || training) && <Training page={page}/>}
    <div hidden={training}>
    {!data?.offices.length ?
    <p role="status" className="mt-load">{error || (data ? "暂无启用的办公室，请联系管理员。" : "正在载入日历…")}
      {error && <button onClick={() => location.reload()}>重新载入</button>}</p> :
    <Planner live={!training} initial={data} submit={body => putJSON<CalendarData>(endpoint, body)}/>}
    </div>
  </div>;
}

function Brand({name,children,level}: {name:string; level:string; children:ReactNode}) {
  const {user} = useBoot();
  return <header className="mt-brand"><div className="mt-wrap">
    <img width="34" height="34" src="/m1/assets/login_crest_white.png" alt=""/>
    <strong>麦田 <span>Family Institute</span></strong>
    {user.feishu_only ? <span className="mt-user">{name} <small>{level}</small></span> : <Dialog>
      <DialogTrigger asChild>
        <button className="mt-user" aria-label={name+" · 修改密码"} title="修改密码">
          {name} <small>{level}</small><ChevronDown size={14}/>
        </button>
      </DialogTrigger>
      <DialogContent aria-describedby={undefined} className="w-[calc(100vw-2rem)] max-w-sm max-h-[90vh] overflow-y-auto">
        <DialogTitle>修改密码</DialogTitle>
        <PasswordForm/>
      </DialogContent>
    </Dialog>}{children}
  </div></header>;
}

// The overview shows actual occupied hours. Individual possible starts stay distinct in the editor.
function Timeline({starts, appointments}: {starts:string[]; appointments: CalendarData["meetings"]}) {
  const bands: {start:number; end:number; title:string; student?:string}[] = [];
  for (const t of starts) {
    const start = minutes(t);
    const tail = bands.at(-1);
    if (tail && start < tail.end) {
      tail.end = start + 120;
      tail.title += "、" + t;
    } else bands.push({start, end:start+120, title:"可约开始时间 " + t});
  }
  for (const a of appointments) {
    const start = minutes(a.slot.slice(-5));
    bands.push({start, end:start+120, student:a.student, title:a.student + " " + timeRange(a.slot.slice(-5))});
  }
  const ends:number[]=[];
  const lanes=bands.sort((a,b)=>a.start-b.start).map(b=>{
    let row=ends.findIndex(end=>end<=b.start);
    if(row<0) row=ends.length;
    ends[row]=b.end;
    return row;
  });
  const height=Math.max(1,ends.length)*30;
  return <span className="mt-track" style={{minHeight:height+16}}>
    {bands.map((b,i) => <span key={b.start} title={b.title} className={b.student ? "mt-event" : "mt-available"}
      style={{...(ends.length>1 ? {top:8+lanes[i]*30,height:27,transform:"none"} : {}),left: (b.start-540)/6 + "%", width: (b.end-b.start)/6 + "%"}}>
      {b.student ? <><LockKeyhole size={12}/>{b.student}</> : <>{clock(b.start)}–{clock(b.end)}</>}
    </span>)}
    {!bands.length && <span className="mt-empty"><Plus size={14}/> 添加时段</span>}
  </span>;
}

function Planner({initial, submit, live}: {
  live:boolean;
  initial:CalendarData; submit:(changes:Changes)=>Promise<CalendarData>
}) {
  const [data,setData] = useState(initial);
  const [draft,setDraft] = useState(() => toDraft(initial));
  const {office,days,interval} = draft;
  const [drag,setDrag] = useState<{id:number;from:number;to:number;open:boolean}>();

  const [history,setHistory] = useState<Draft[]>([]);
  const [week,setWeek] = useState(0);
  const [day,setDay] = useState(0);
  const [overview,setOverview] = useState(false);
  const [saving,setSaving] = useState(false);
  const [error,setError] = useState("");
  const [message,setMessage] = useState("");
  const copyDialog = useRef<HTMLDialogElement>(null);
  const [targets,setTargets] = useState<string[]>([]);
  const [copyWeek,setCopyWeek] = useState(false);
  const work = useRef<HTMLDivElement>(null);
  const dates = Array.from({length:Math.min(7,days-week*7)},(_,i) => addDays(data.today,1+week*7+i));
  const focus = dates[day];
  const until = addDays(data.today,days);
  const active = [...draft.selected].filter(k => k.slice(0,10) <= until);
  const moving = !!data.office_id && data.office_id !== office;
  const dirty = data.interval !== interval || initialOffice(data) !== office || data.days !== days || data.availability.length !== active.length ||
    data.availability.some(k => !draft.selected.has(k));
  const closed = new Set(data.closures[office] || []);
  // Preview the new spacing before saving. Session duration stays at two hours.
  const locked = new Set(data.meetings.flatMap(m => data.slots
    .filter(t => Math.abs(minutes(t)-minutes(m.slot.slice(-5))) < interval)
    .map(t => slotKey(m.slot.slice(0,10), t))));
  const editable = (k:string) => !closed.has(k) && !locked.has(k);
  function rangeSelection(range:typeof drag) {
    const next = new Set(draft.selected);
    if (!range) return next;
    for (let i=Math.min(range.from,range.to);i<=Math.max(range.from,range.to);i++) {
      const key=slotKey(focus,data.slots[i]);
      if (editable(key)) range.open ? next.add(key) : next.delete(key);
    }
    return next;
  }
  function beginDrag(e:React.PointerEvent<HTMLButtonElement>,start:string,open:boolean) {
    if (!e.isPrimary || e.button!==0 || drag) return;
    const from=data.slots.indexOf(start);
    const range={id:e.pointerId,from,to:from,open};
    // Freeze the hit areas so live updates cannot shift a drag to a different row.
    const cells=Array.from(work.current!.querySelectorAll<HTMLElement>("[data-start]"),
      el=>({rect:el.getBoundingClientRect(),index:data.slots.indexOf(el.dataset.start || "")}));
    // Keep the live endpoint independent of React's batched pointer events.
    const events=new AbortController();
    const track=(event:PointerEvent)=>{
      if (event.pointerId!==range.id) return;
      const cell=cells.find(({rect:r})=>{
        return event.clientX>=r.left && event.clientX<=r.right &&
          event.clientY>=r.top && event.clientY<=r.bottom;
      });
      const to=cell?.index ?? -1;
      if (to>=0 && to!==range.to) {
        range.to=to;
        setDrag({...range});
      }
    };
    const stop=()=>{
      events.abort();
      setDrag(undefined);
    };
    const finish=(event:PointerEvent)=>{
      if(event.pointerId!==range.id) return;
      track(event);
      update({selected:rangeSelection(range)});
      stop();
    };
    const options={capture:true,signal:events.signal};
    window.addEventListener("pointermove",track,options);
    window.addEventListener("pointerup",finish,options);
    window.addEventListener("pointercancel",stop,options);
    window.addEventListener("blur",stop,{signal:events.signal});
    setDrag({...range});
  }
  const selected = rangeSelection(drag);
  const appointments = (date:string) => data.meetings.filter(m => m.slot.startsWith(date));
  const enabled = (d:string) => data.slots.filter(t => editable(slotKey(d,t)) && selected.has(slotKey(d,t)));
  const sessions = appointments(focus);
  const first = dates[0], last = dates[dates.length-1];
  const lastName = last.slice(0,7) === first.slice(0,7) ? parseDay(last).getDate()+"日" : dayName(last);
  const weekLabel = dayName(first) + (dates.length > 1 ? " – " + lastName : "");
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = true; };
    window.addEventListener("beforeunload",warn);
    return () => window.removeEventListener("beforeunload",warn);
  },[dirty]);

  // Refresh assignments in an open calendar tab without replacing unsaved changes.
  useEffect(() => {
    if (!live || dirty || saving || drag) return;
    let stopped = false, loading = false;
    async function refresh() {
      if (document.hidden || loading) return;
      loading = true;
      try {
        const current = await getJSON<CalendarData>(endpoint);
        if (stopped) return;
        if (current.today !== data.today || current.revision !== data.revision) {
          setDraft(toDraft(current));
          setHistory([]);
          setWeek(0);
          setDay(0);
        }
        setData(current);
        setError("");
      } catch (e) {
        if (!stopped) setError(errorText(e));
      } finally { loading = false; }
    }
    const interval = window.setInterval(refresh, 30000);
    window.addEventListener("focus",refresh);
    document.addEventListener("visibilitychange",refresh);
    return () => {
      stopped = true;
      clearInterval(interval);
      window.removeEventListener("focus",refresh);
      document.removeEventListener("visibilitychange",refresh);
    };
  }, [live, dirty, saving, data.today, data.revision, !!drag]);

  function go(index:number) {
    setDrag(undefined);
    setWeek(Math.floor(index/7));
    setDay(index%7);
    setOverview(false);
  }
  function update(change: Partial<Draft>) {
    setHistory(h => [...h.slice(-39),draft]);
    setDraft({...draft,...change});
    setError(""); setMessage("");
    if (change.days && week*7+day >= change.days) go(0);
  }
  function undo(){
    const prev = history.at(-1);
    if (!prev) return;
    if (week*7+day >= prev.days) go(0);
    setDraft(prev); setHistory(history.slice(0,-1));
    setError(""); setMessage("");
  }
  function toggle(keys:string[]) {
    const available = keys.filter(editable);
    const next = new Set(selected);
    const open = available.some(k => !selected.has(k));
    available.forEach(k => open ? next.add(k) : next.delete(k));
    update({selected:next});
  }
  function copy() {
    const next = new Set(selected);
    for (const target of copyWeek ? dates : targets) {
      const from = copyWeek ? addDays(target,-7) : focus;
      for (const t of data.slots) {
        const key = slotKey(target,t);
        if (!editable(key)) continue;
        if (selected.has(slotKey(from,t))) next.add(key);
        else next.delete(key);
      }
    }
    update({selected:next});
    copyDialog.current?.close();
  }
  async function save() {
    if (!office || saving || !dirty) return;
    setSaving(true); setError("");
    try {
      const result = await submit({today:data.today,days,interval,office_id:office,revision:data.revision,availability:active});
      setData(result); setDraft(toDraft(result)); setHistory([]); setMessage("已保存");
    } catch(e){ setError(errorText(e)); }
    finally { setSaving(false); }
  }
  function group(morning:boolean) {
    const times = data.slots.filter(t => (t < "12:00") === morning);
    const choices = times.filter(t => !locked.has(slotKey(focus,t)));
    const keys = choices.map(t => slotKey(focus,t)).filter(editable);
    const all = keys.every(k => selected.has(k));
    const meetings = sessions.filter(m => (m.slot.slice(-5) < "12:00") === morning);
    return <section className="mt-group">
      <h3>{morning ? <Sunrise size={18}/> : <Sun size={17}/>} {morning ? "上午" : "下午"}
        {!!keys.length && <button onClick={() => toggle(keys)}>{all ? "清空" : "全选"}</button>}</h3>
      {meetings.map(a => <div className="mt-booked" key={a.slot}>
        <LockKeyhole size={15}/><strong>{a.student}</strong>{timeRange(a.slot.slice(-5))}<small>已预约</small>
      </div>)}
      <div className="mt-times">{choices.map(t => {
        const k = slotKey(focus,t), blocked = closed.has(k), on = !blocked && selected.has(k);
        return <button key={k} className="mt-time" aria-pressed={on} disabled={blocked} data-start={t}
          onPointerDown={e=>beginDrag(e,t,!on)}
          onClick={e=>{if (e.detail===0) toggle([k])}}
          aria-label={dayName(focus)+" "+timeRange(t)+(blocked ? " 办公室休息" : on ? " 可约" : " 未开放")}>
          {on && <Check size={14} strokeWidth={2.5}/>} {timeRange(t)}
        </button>;
      })}</div>
      {keys.length < choices.length && <small>划线时段为办公室休息时间</small>}
    </section>;
  }
  return <>
    <main>
      <fieldset disabled={saving}>
        <div className="mt-hero"><Harvest/><div className="mt-wrap">
          <h1>My availability</h1>
          <div className="mt-prefs">
            <label><MapPin size={16}/>{data.offices.find(o=>o.id===office)?.name}办公室<ChevronDown size={14}/>
              <select aria-label="所在办公室" value={office} onChange={e=>{
                const id=Number(e.target.value);
                if (id !== office) update({office:id,selected:new Set(id===data.office_id?data.availability:[])});
              }}>{data.offices.map(o=><option value={o.id} key={o.id}>{o.name}</option>)}</select>
            </label>
            <label><CalendarDays size={16}/>提前开放 {period(days)}<ChevronDown size={14}/>
              <select aria-label="提前开放" value={days} onChange={e=>update({days:Number(e.target.value)})}>
                {periods.map(n=><option key={n} value={n}>{period(n)}</option>)}
              </select>
            </label>
            <span>至 {dayName(until)}</span>
          </div>
        </div></div>
        <div className="mt-wrap">
          <div className="mt-rules">
            <div>
              <label className="mt-spacing">接待间隔
                <select aria-label="接待间隔" value={interval} onChange={e=>update({interval:Number(e.target.value)})}>
                  {[120,90,60,30].map(n=><option key={n} value={n}>{n===120?"2 小时 · 不重叠":n+" 分钟"}</option>)}
                </select>
              </label>
              <p>每场 2 小时。13:00 开始第一场，最早 {clock(780+interval)} 接待下一位。{interval<120 && <b>两场会重叠。</b>}</p>
            </div>
          </div>
          {moving && <p className="mt-warning">保存后将收回原办公室的时段，请为新办公室重新排班。已有预约请先联系管理员改派。</p>}
          {selected.size > active.length && <p className="mt-warning">保存后将收回开放周期外的 {selected.size-active.length} 个开始时间。</p>}
          <div ref={work} className="mt-work">
            <section className="mt-week" aria-label="每周排班">
              <div className="mt-nav">
                <button aria-label="上一周" disabled={!week} onClick={()=>go((week-1)*7)}><ChevronLeft size={18}/></button>
                <h2>{weekLabel}</h2>
                <button aria-label="下一周" disabled={(week+1)*7>=days} onClick={()=>go((week+1)*7)}><ChevronRight size={18}/></button>
                {!!week && <button className="mt-copy" onClick={()=>{setCopyWeek(true);copyDialog.current?.showModal()}}><Copy size={15}/>沿用前一周</button>}
                {!week && <span className="mt-zone"><Clock3 size={14}/> 北京时间</span>}
              </div>
              <div className="mt-days">{dates.map((d,i)=><button key={d} aria-pressed={day===i} onClick={()=>go(week*7+i)}>
                {wdOf(d)}<b>{parseDay(d).getDate()}</b>
                <span>{!!enabled(d).length&&<i/>}{!!appointments(d).length&&<i className="rose"/>}</span>
              </button>)}</div>
              <div className="mt-guide"><span><i/>可约范围</span><span><i className="rose"/>已预约</span>
                <span className="mt-desktop">点击日期编辑当天排班</span>
                <button aria-expanded={overview} onClick={()=>setOverview(!overview)}>{overview?"收起":"查看"}周排班 <ChevronDown size={14}/></button>
              </div>
              <div className="mt-chart" data-open={overview}>
                <div className="mt-axis"><span>日期</span><div>{["09","11","13","15","17","19"].map(t=><span key={t}>{t}:00</span>)}</div></div>
                {dates.map((d,i)=>{
                  const starts=enabled(d), booked=appointments(d);
                  return <button className="mt-row" key={d} aria-pressed={day===i}
                    aria-label={dayName(d)+" "+wdOf(d)+"，"+starts.length+" 个开始时间可约，"+booked.length+" 场已预约"}
                    onClick={()=>go(week*7+i)}>
                    <span className="mt-date"><b>{parseDay(d).getDate()}</b>{wdOf(d)}</span>
                    <Timeline starts={starts} appointments={booked}/><ChevronRight size={15}/>
                  </button>;
                })}
              </div>
            </section>
            <section className="mt-editor" aria-label="编辑当天排班">
              <div className="mt-ed-title"><h2>{dayName(focus)} <span>{wdOf(focus)}</span></h2>
                <button className="mt-copy" onClick={()=>{setCopyWeek(false);setTargets([]);copyDialog.current?.showModal()}}><Copy size={15}/>复制到其他天</button>
              </div>
              <p>点击或拖选时段，从已选时段拖动可取消。</p>
              <div className="mt-groups" key={focus}>{group(true)}{group(false)}</div>
              <div className="mt-bottom">
                <span>已开放 <b>{enabled(focus).length}</b> 个开始时间</span>
                <button onClick={()=>toggle(data.slots.map(t=>slotKey(focus,t)))} disabled={!data.slots.some(t=>editable(slotKey(focus,t)))}>
                  {enabled(focus).length===data.slots.filter(t=>editable(slotKey(focus,t))).length?"清空全天":"开放全天"}
                </button>
              </div>
            </section>
          </div>
          <section className="mt-agenda">
            <h2>我的预约 <span>{data.meetings.length}</span></h2>
            {!data.meetings.length ? <p>暂无已分配的预约。</p> : <div>{data.meetings.map(m=>{
              const date=m.slot.slice(0,10), index=Math.round((+parseDay(date)- +parseDay(data.today))/86400000)-1;
              const canJump=index>=0 && index<days;
              return <button key={m.slot} disabled={!canJump} onClick={()=>{
                go(index); work.current?.scrollIntoView({block:"start"});
              }}><span className="mt-badge">{m.student.slice(0,1)}</span><span><strong>{m.student}</strong> · {m.office}
                <small>{md(date)} {wdOf(date)}　{timeRange(m.slot.slice(-5))}</small></span>
                {canJump && <ArrowRight size={16}/>}</button>;
            })}</div>}
          </section>
        </div>
      </fieldset>
      <footer className="mt-save" data-dirty={dirty}>
        <div className="mt-wrap">
          {error && <div role="alert">{error} <button onClick={()=>location.reload()}>重新载入</button></div>}
          <span role="status">{dirty ? "有未保存的修改" : <><Check size={16}/>{message || "排班已保存"}</>}</span>
          {dirty && history.length>0 && <button disabled={saving} onClick={undo}><Undo2 size={15}/>撤销</button>}
          {dirty && <button className="mt-submit" disabled={saving} onClick={save}>{saving?"保存中…":"保存排班"}</button>}
        </div>
      </footer>
    </main>
    <dialog ref={copyDialog} aria-labelledby="mt-copy-title">
      <h2 id="mt-copy-title">{copyWeek ? "沿用前一周" : "复制 " + dayName(focus) + " 的排班"}
        <button aria-label="关闭" onClick={()=>copyDialog.current?.close()}><X size={18}/></button>
      </h2>
      <p>{copyWeek ? "本周将按上周同一天的排班重新设置。" : "选择要覆盖的日期。"}已预约和办公室休息时段保持不变。</p>
      {!copyWeek && <div className="mt-options">{Array.from({length:days},(_,i)=>addDays(data.today,i+1)).map(d=>
        <button key={d} disabled={d===focus} aria-pressed={targets.includes(d)}
          onClick={()=>setTargets(targets.includes(d)?targets.filter(t=>t!==d):[...targets,d])}>{wdOf(d)}<b>{md(d)}</b></button>)}</div>}
      <button className="mt-submit" disabled={!copyWeek && !targets.length} onClick={copy}>{copyWeek ? "沿用排班" : "复制排班"}</button>
    </dialog>
  </>;
}
