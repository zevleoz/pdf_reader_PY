import { useEffect, useRef, useState, type ReactNode } from "react";
import { ArrowRight, Check, ChevronDown, ChevronLeft, ChevronRight,
  Copy, LockKeyhole, LogOut, Sun, Sunrise, Undo2, X } from "lucide-react";
import { errorText, getJSON, putJSON } from "@/lib/api";
import { logout, useBoot } from "@/lib/boot";
import { addDays, md, parseDay, slotKey, timeRange, wdOf } from "./booking/model";
import WeekGrid from "./WeekGrid";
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

function Planner({initial, submit, live}: {
  live:boolean;
  initial:CalendarData; submit:(changes:Changes)=>Promise<CalendarData>
}) {
  const [data,setData] = useState(initial);
  const [draft,setDraft] = useState(() => toDraft(initial));
  const {office,days,interval} = draft;
  const [drag,setDrag] = useState(false);
  const [touchDrag,setTouchDrag] = useState(false);
  useEffect(()=>{if(!live)setTouchDrag(false)},[live]);
  const dayDialog = useRef<HTMLDialogElement>(null);
  const [history,setHistory] = useState<Draft[]>([]);
  const [week,setWeek] = useState(0);
  const [day,setDay] = useState(0);
  const [saving,setSaving] = useState(false);
  const [error,setError] = useState("");
  const [message,setMessage] = useState("");
  const head=useRef<HTMLDivElement>(null);
  const [headVisible,setHeadVisible]=useState(true);
  useEffect(()=>{
    const observer=new IntersectionObserver(([entry])=>setHeadVisible(entry.intersectionRatio>.6),{threshold:.6});
    observer.observe(head.current!);
    return ()=>observer.disconnect();
  },[]);
  const copyDialog = useRef<HTMLDialogElement>(null);
  const [targets,setTargets] = useState<string[]>([]);
  const [copyWeek,setCopyWeek] = useState(false);
  const dates = Array.from({length:Math.min(7,days-week*7)},(_,i) => addDays(data.today,1+week*7+i));
  const focus = dates[day];
  const until = addDays(data.today,days);
  const active = [...draft.selected].filter(k => k.slice(0,10) <= until);
  const moving = !!data.office_id && data.office_id !== office;
  const dirty = data.interval !== interval || initialOffice(data) !== office || data.days !== days || data.availability.length !== active.length ||
    data.availability.some(k => !draft.selected.has(k));
  const closed = new Set(data.closures[office] || []);
  // Preview the new spacing before saving. Session duration stays at two hours.
  const blocked = new Map<string,CalendarData["meetings"][number]>();
  for(const m of data.meetings) {
    const date=m.slot.slice(0,10);
    for(const t of data.slots) {
      const k=slotKey(date,t);
      if(Math.abs(minutes(t)-minutes(m.slot.slice(-5)))<interval && (!blocked.has(k)||m.slot===k))
        blocked.set(k,m);
    }
  }
  const editable = (k:string) => !closed.has(k) && !blocked.has(k);
  const selected=draft.selected;
  const appointments = (date:string) => data.meetings.filter(m => m.slot.startsWith(date));
  const enabled = (d:string) => data.slots.filter(t => editable(slotKey(d,t)) && selected.has(slotKey(d,t)));
  const weekCount=dates.reduce((total,d)=>total+enabled(d).length,0);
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
      if (document.hidden || loading || dayDialog.current?.open || copyDialog.current?.open) return;
      loading = true;
      try {
        const current = await getJSON<CalendarData>(endpoint);
        if (stopped) return;
        if (current.today !== data.today || current.revision !== data.revision) {
          dayDialog.current?.close();
          copyDialog.current?.close();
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
  }, [live, dirty, saving, data.today, data.revision, drag]);

  function go(index:number) {
    setDrag(false);
    setWeek(Math.floor(index/7));
    setDay(index%7);
  }
  function update(change: Partial<Draft>) {
    if(change.selected && Object.keys(change).length===1 && change.selected.size===selected.size &&
       [...selected].every(k=>change.selected!.has(k)))return;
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
  useEffect(()=>{
    if (!live || drag || saving || !history.length) return;
    const handle=(e:KeyboardEvent)=>{
      if((e.metaKey||e.ctrlKey)&&!e.shiftKey&&e.key.toLowerCase()==="z"&&!document.querySelector("dialog[open]")){
        e.preventDefault();
        undo();
      }
    };
    window.addEventListener("keydown",handle);
    return ()=>window.removeEventListener("keydown",handle);
  },[live,drag,saving,history,week,day]);

  function openDay(index:number) {
    go(index);
    dayDialog.current?.showModal();
  }
  function showCopy(previous:boolean) {
    dayDialog.current?.close();
    setCopyWeek(previous);
    setTargets([]);
    copyDialog.current?.showModal();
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
    const choices = times.filter(t => !blocked.has(slotKey(focus,t)));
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
          onClick={()=>toggle([k])}
          aria-label={dayName(focus)+" "+timeRange(t)+(blocked ? " 办公室休息" : on ? " 可约" : " 未开放")}>
          {on && <Check size={14} strokeWidth={2.5}/>} {timeRange(t)}
        </button>;
      })}</div>
      {keys.length < choices.length && <small>划线时段为办公室休息时间</small>}
    </section>;
  }
  const published=new Set(data.availability);
  const added=active.filter(k=>!published.has(k)).length;
  const removed=data.availability.filter(k=>!selected.has(k)||k.slice(0,10)>until).length;
  const summary=[added&&"新增 "+added,removed&&"取消 "+removed].filter(Boolean).join(" · ");
  const saveButton=<button className="mt-submit" disabled={saving||!dirty||drag} onClick={save}>
    {saving?"保存中…":dirty?<>保存排班<ArrowRight size={17}/></>:<><Check size={16}/>已保存</>}
  </button>;
  const undoButton=<button className="mt-undo" disabled={!history.length||saving||drag} onClick={undo} title="撤销上一步 (⌘ / Ctrl + Z)"><Undo2 size={15}/>撤销</button>;
  return <>
    <main className="mt-planner">
      <fieldset disabled={saving}>
        <div className="mt-wrap">
          <div className="mt-head" ref={head}>
            <h1>My availability</h1>
            <div className="mt-prefs">
              <label>办公室<strong>{data.offices.find(o=>o.id===office)?.name}<ChevronDown size={14}/></strong>
                <select aria-label="所在办公室" value={office} onChange={e=>{
                  const id=Number(e.target.value);
                  if(id!==office)update({office:id,selected:new Set(id===data.office_id?data.availability:[])});
                }}>{data.offices.map(o=><option value={o.id} key={o.id}>{o.name}</option>)}</select>
              </label>
              <label title={"开放至 "+dayName(until)}>提前开放<strong>{period(days)}<ChevronDown size={14}/></strong>
                <select aria-label="提前开放" value={days} onChange={e=>update({days:Number(e.target.value)})}>
                  {periods.map(n=><option key={n} value={n}>{period(n)} · 至 {dayName(addDays(data.today,n))}</option>)}
                </select>
              </label>
              <label title="同一老师接待两位学生的最短开场间隔">接待间隔<strong>{interval} 分钟<ChevronDown size={14}/></strong>
                <select aria-label="接待间隔" value={interval} onChange={e=>update({interval:Number(e.target.value)})}>
                  {[120,90,60,30].map(n=><option key={n} value={n}>{n} 分钟 · {n===120?"不重叠":"可重叠"}</option>)}
                </select>
              </label>
            </div>
            {saveButton}
          </div>
          {interval<120&&<p className="mt-note">每场仍为 2 小时。若 13:00 接待第一位，最早可在 {clock(780+interval)} 接待下一位，两场会重叠。</p>}
          {moving && <p className="mt-warning">保存后将收回原办公室的时段，请为新办公室重新排班。已有预约请先联系管理员改派。</p>}
          {selected.size > active.length && <p className="mt-warning">保存后将收回开放周期外的 {selected.size-active.length} 个开始时间。</p>}
          <div className="mt-work">
            <div className="mt-weekbar" data-touch={touchDrag}>
              <h2>{weekLabel}</h2>
              <div className="mt-arrows">
                <button aria-label="上一周" disabled={!week} onClick={()=>go((week-1)*7)}><ChevronLeft size={17}/></button>
                <button aria-label="下一周" disabled={(week+1)*7>=days} onClick={()=>go((week+1)*7)}><ChevronRight size={17}/></button>
              </div>
              <div className="mt-key">
                <span><i className="is-open"/>可约</span><span><i className="is-booked"/>已预约</span>
                <span><i/>未开放</span>
                {!!closed.size&&<span><i className="is-closed"/>休息</span>}
                <button aria-pressed={touchDrag} className="mt-touch" onClick={()=>setTouchDrag(!touchDrag)}>{touchDrag?"完成":"拖选"}</button>
              </div>
            </div>
            <WeekGrid key={dates.join()} dates={dates} slots={data.slots} selected={selected} closed={closed} blocked={blocked}
              live={live} touchDrag={touchDrag} saving={saving} onDrag={setDrag} openDay={col=>openDay(week*7+col)}
              onSelect={next=>update({selected:next})}/>
            <div className="mt-tools">
              <strong>本周 {weekCount} 个可约开始时间</strong>
              {!!week&&<button className="mt-copy" onClick={()=>showCopy(true)}><Copy size={15}/>沿用前一周</button>}
              {!dirty&&undoButton}
            </div>
          </div>
          <section className="mt-agenda">
            <h2>我的预约 <span>{data.meetings.length}</span></h2>
            {!data.meetings.length ? <p>暂无已分配的预约。</p> : <div>{data.meetings.map(m=>{
              const date=m.slot.slice(0,10), index=Math.round((+parseDay(date)- +parseDay(data.today))/86400000)-1;
              const canJump=index>=0 && index<days;
              return <button key={m.slot} disabled={!canJump} onClick={()=>{
                openDay(index);
              }}><span className="mt-badge">{m.student.slice(0,1)}</span><span><strong>{m.student}</strong> · {m.office}
                <small>{md(date)} {wdOf(date)}　{timeRange(m.slot.slice(-5))}</small></span>
                {canJump && <ArrowRight size={16}/>}</button>;
            })}</div>}
          </section>
        </div>
      </fieldset>
      <footer className="mt-save" data-dirty={dirty} data-top={headVisible}>
        <div className="mt-wrap">
          {error && <div role="alert">{error} <button onClick={()=>location.reload()}>重新载入</button></div>}
          <span role="status">{dirty?(summary?summary+" · 未保存":"有未保存的修改"):message}</span>
          {dirty&&<>{undoButton}{!headVisible&&saveButton}</>}
        </div>
      </footer>
    </main>
    <dialog ref={dayDialog} aria-labelledby="mt-day-title">
      <h2 id="mt-day-title">{dayName(focus)} {wdOf(focus)}
        <button aria-label="关闭" onClick={()=>dayDialog.current?.close()}><X size={18}/></button>
      </h2>
      <div className="mt-day-actions">
        <button className="mt-copy" onClick={()=>showCopy(false)}><Copy size={15}/>复制到其他天</button>
        <button onClick={()=>toggle(data.slots.map(t=>slotKey(focus,t)))} disabled={!data.slots.some(t=>editable(slotKey(focus,t)))}>
          {enabled(focus).length===data.slots.filter(t=>editable(slotKey(focus,t))).length?"清空全天":"开放全天"}
        </button>
      </div>
      {group(true)}{group(false)}
      <div className="mt-day-actions">
        <span>已选 {enabled(focus).length} 个开始时间</span>
        <button className="mt-submit" onClick={()=>dayDialog.current?.close()}>返回周排班</button>
      </div>
    </dialog>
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
