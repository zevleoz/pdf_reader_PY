import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { CalendarDays, Check, ChevronLeft, ChevronRight, Clock3, MapPin, RefreshCw, Users } from "lucide-react";
import { errorText, getJSON, postJSON } from "@/lib/api";
import { useCrumb } from "@/shell/crumbs";
import { addDays, md, parseDay, timeRange, todayKey, wdOf } from "./booking/model";
import "./team.css";

type Cell = {
  time: string; closed: boolean; booked: number; pending: number; remaining: number;
  published: number[]; available: number[]; busy: number[];
};
type Office = {
  id: number; name: string; staffed: boolean; people: {id: number; name: string; level:string; interval:number}[]; slots: Cell[];
};
type RequestRow = {id:number; name:string; when:string; office:string; office_id:number};
type Teacher = {id:number; name:string; level:string};
type Assignments = {
  queue: RequestRow[];
  candidates:(r:RequestRow)=>Promise<Teacher[]>;
  assign:(r:RequestRow,teacher:Teacher)=>Promise<void>;
};
type Snapshot = {date: string; offices: Office[]; queue:RequestRow[]};
const format = (d:string) => (parseDay(d).getMonth()+1)+"月"+parseDay(d).getDate()+"日";

export default function Team() {
  const {setTitle} = useCrumb();
  const [params] = useSearchParams();
  const today = todayKey();
  const [date,setDate] = useState(() => addDays(today,1));
  const [snapshot,setSnapshot] = useState<Snapshot>();
  const [error,setError] = useState("");
  const [reload,setReload] = useState(0);
  useEffect(() => {
    setTitle("团队排班");
    document.title = "团队排班 · 麦田 Family Institute";
    return () => setTitle("");
  },[setTitle]);
  useEffect(() => {
    let live = true, loading = false;
    async function load() {
      if (loading || !live || document.hidden) return;
      loading = true;
      try {
        const result = await getJSON<Snapshot>("/api/institute/team?date="+date);
        if (live) { setSnapshot(result); setError(""); }
      } catch(e) {
        if (live) setError(errorText(e));
      } finally { loading = false; }
    }
    load();
    const timer = window.setInterval(load, 30000);
    document.addEventListener("visibilitychange",load);
    window.addEventListener("focus",load);
    return () => {
      live = false;
      clearInterval(timer);
      document.removeEventListener("visibilitychange",load);
      window.removeEventListener("focus",load);
    };
  },[date,reload]);
  return <TeamBoard initialInbox={params.get("view")==="assign"} today={today} date={date} setDate={setDate} error={error}
    offices={snapshot?.date === date ? snapshot?.offices : undefined}
    queue={snapshot?.queue || []}
    candidates={async r=>(await getJSON<{candidates:Teacher[]}>("/api/institute/team/"+r.id)).candidates}
    assign={async (r,t)=>{
      await postJSON("/api/institute/team/"+r.id,{office_id:r.office_id,when:r.when,assessor_id:t.id});
      setSnapshot(undefined);
      setReload(n=>n+1);
    }}
    actions={<>
      <button onClick={()=>{setSnapshot(undefined);setError("");setReload(n=>n+1)}}><RefreshCw size={15}/>刷新</button>
      <Link to="/calendar">My availability</Link>
      <Link to="/booking"><CalendarDays size={16}/>预约日历</Link>
    </>}/>;
}

function status(slot:Cell,id:number) {
  if (slot.busy.includes(id)) return "已有预约";
  if (!slot.published.includes(id)) return "未开放";
  if (slot.closed) return "办公室休息";
  return slot.available.includes(id) ? "可接待" : "已无余位";
}

export function TeamBoard({today,date,setDate,offices,actions,error,queue,candidates,assign,initialInbox=false}:Assignments & {
  initialInbox?:boolean;
  today:string; date:string; setDate:(day:string)=>void; offices?:Office[]; actions?:ReactNode; error?:string;
}) {
  const detailRef = useRef<HTMLElement>(null);
  const gridRef = useRef<HTMLDivElement>(null);
  const [chosen,choose] = useState<{id:number; time:string}>();
  const [inbox,setInbox] = useState(initialInbox);
  const [notice,setNotice] = useState("");
  const [byPerson,setByPerson] = useState(false);
  const [officeId,setOfficeId] = useState(0);
  const [personId,setPersonId] = useState(0);
  const start = addDays(today,1), end = addDays(today,29);
  const offset = Math.round((+parseDay(date)- +parseDay(start))/86400000);
  const week = Math.floor(offset/7)*7;
  const dates = Array.from({length:Math.min(7,29-week)},(_,i)=>addDays(start,week+i));
  const places = offices || [];
  const selected = places.find(o=>o.id===chosen?.id) || places.find(o=>o.slots.some(s=>s.remaining)) || places[0];
  const slot = selected?.slots.find(s=>s.time===chosen?.time) || selected?.slots.find(s=>s.remaining) || selected?.slots[0];
  const all = places.flatMap(o=>o.people.map(p=>({...p,office:o})));
  const visible = all.filter(p=>(!officeId||p.office.id===officeId) && (!personId||p.id===personId));
  function pick(o:Office,s:Cell) {
    choose({id:o.id,time:s.time});
    if (window.matchMedia("(max-width: 1099px)").matches) {
      requestAnimationFrame(()=>detailRef.current?.scrollIntoView({block:"start"}));
    }
    setByPerson(false);
  }
  function showOffice(o:Office) {
    setOfficeId(o.id);setPersonId(0);setByPerson(true);
  }
  const detail = selected && slot && <aside ref={detailRef} className="tm-detail" aria-label="时段详情" aria-live="polite">
    <button className="tm-back" onClick={()=>gridRef.current?.scrollIntoView({block:"start"})}><ChevronLeft size={14}/>返回余位表</button>
    <div className="tm-place"><MapPin size={16}/>{selected.name}办公室 <span>{format(date)} · {wdOf(date)}</span></div>
    <h2>{timeRange(slot.time)}</h2>
    <div className="tm-counts">
      <div><b>{slot.published.length}</b>排班老师</div>
      <div><b>{slot.booked}</b>已约家庭</div>
      <div><b>{slot.remaining}</b>剩余名额</div>
    </div>
    {slot.closed ? <p>办公室已关闭这个开始时间。</p> :
     !selected.staffed ? <p>尚未启用团队排班，名额按办公室日历计算。</p> :
     slot.pending ? <p>有 {slot.pending} 单待分配，已预留名额。</p> :
     <p>余位已扣除重叠预约，受办公室上限约束。</p>}
    <h3>接待老师 <small>{selected.people.length} 人</small></h3>
    {selected.people.length ? selected.people.map(p=>
      <div className="tm-person" key={p.id}>
        <span>{p.name.slice(0,1)}</span>{p.name}
        <small data-state={status(slot,p.id)}>{status(slot,p.id)}</small>
      </div>) : <p>该办公室暂未安排老师。</p>}
    <button className="tm-more" onClick={()=>showOffice(selected)}>查看全天排班 <ChevronRight size={15}/></button>
  </aside>;
  return <section className="tm-page">
    <header><div><h1>团队排班</h1><p>麦田 Family Institute · 北京时间 · 每场 2 小时</p></div>
      <div className="tm-actions">{actions}</div></header>
    <div className="tm-tabs">
      <button aria-pressed={!inbox} onClick={()=>setInbox(false)}>排班总览</button>
      <button aria-pressed={inbox} onClick={()=>setInbox(true)}>待分配 <b>{queue.length}</b></button>
    </div>
    {inbox ? <section className="tm-inbox">
      <p>全部办公室 · 按预约时间排序。名额已保留，请为每个家庭指定一位测评老师。</p>
      {notice && <div role="status">{notice}</div>}
      {error ? <p role="alert">{error}</p> : !offices ? <p>正在更新…</p> : !queue.length ?
        <h3>暂无待分配的预约</h3> : queue.map(r=>
          <Assignment key={r.id+"-"+r.when+"-"+r.office_id} row={r} candidates={candidates}
            assign={async (r,t)=>{setNotice("");await assign(r,t);setNotice(r.name+" 的测评已分配给 "+t.name)}}/>)}
    </section> : <>
    <nav className="tm-dates" aria-label="查看日期">
      <button aria-label="上一周" disabled={!week} onClick={()=>setDate(addDays(start,week-7))}><ChevronLeft size={17}/></button>
      {dates.map(d=><button key={d} aria-pressed={date===d} onClick={()=>setDate(d)}>
        {d===start?"明天":wdOf(d)}<b>{md(d)}</b>
      </button>)}
      <button aria-label="下一周" disabled={week+7>=29} onClick={()=>setDate(addDays(start,week+7))}><ChevronRight size={17}/></button>
    </nav>
    <div className="tm-switch">
      <button aria-pressed={!byPerson} onClick={()=>setByPerson(false)}><Clock3 size={16}/>办公室余位</button>
      <button aria-pressed={byPerson} onClick={()=>{setByPerson(true);setOfficeId(0);setPersonId(0)}}><Users size={16}/>老师排班</button>
      <span>{format(date)} · {wdOf(date)}</span>
    </div>
    {error && <p role="alert">加载失败，{error}。请刷新后再查看。</p>}
    {!offices ? !error && <p role="status">正在读取团队排班…</p> : !places.length ? <p>暂无启用的办公室。</p> :
      byPerson ? <>
        <div className="tm-filters">
          <select aria-label="筛选办公室" value={officeId} onChange={e=>{setOfficeId(+e.target.value);setPersonId(0)}}>
            <option value={0}>全部办公室</option>{places.map(o=><option key={o.id} value={o.id}>{o.name}</option>)}
          </select>
          <select aria-label="筛选老师" value={personId} onChange={e=>setPersonId(+e.target.value)}>
            <option value={0}>全部老师</option>
            {Array.from(new Map(all.filter(p=>!officeId||officeId===p.office.id).map(p=>[p.id,p])).values())
              .map(p=><option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          <p>显示老师提交的开始时间。点选时间查看实际余位。</p>
        </div>
        {!visible.length && <p>暂无接待老师。</p>}
        {visible.map(p=><div className="tm-plan" key={p.office.id+"-"+p.id}>
          <div><b>{p.name} · {p.level}</b><p>{p.office.name}办公室 · 间隔 {p.interval} 分钟</p></div>
          <div>{p.office.slots.some(s=>s.published.includes(p.id)) ? p.office.slots.filter(s=>s.published.includes(p.id)).map(s=>
            <button key={s.time} data-state={status(s,p.id)} onClick={()=>pick(p.office,s)}>
              {timeRange(s.time)} {status(s,p.id)==="可接待"?<Check size={14}/>:<small>{status(s,p.id)}</small>}
            </button>) : <p>当天未开放</p>}</div>
        </div>)}
      </> : <div className="tm-work">
        <div ref={gridRef} className="tm-matrix">
          <p>数字为剩余名额。选择时段查看老师和已约人数。</p>
          <div className="tm-scroll"><table>
            <thead><tr><th>起止时间</th>{places.map(o=><th key={o.id}>{o.name}</th>)}</tr></thead>
            <tbody>{places[0].slots.map((row,i)=><tr key={row.time}>
              <th scope="row">{timeRange(row.time)}</th>
              {places.map(o=>{
                const s=o.slots[i];
                const label=s.closed?"休息":s.remaining?"余 "+s.remaining:s.booked?"已满":"无余位";
                return <td key={o.id}><button aria-label={o.name+" "+timeRange(s.time)+" "+label+" 已约 "+s.booked}
                  data-open={s.remaining>0} data-full={!s.remaining&&s.booked>0}
                  aria-pressed={o.id===selected?.id&&s.time===slot?.time} onClick={()=>pick(o,s)}>
                  <b>{s.closed?"休息":s.remaining|| (s.booked?"已满":"—")}</b>
                  {!!s.booked && <small>已约 {s.booked}</small>}
                </button></td>;
              })}
            </tr>)}</tbody>
          </table></div>
        </div>
        {detail}
      </div>}
    </>}
  </section>;
}


function Assignment({row,candidates,assign}:{row:RequestRow} & Omit<Assignments,"queue">) {
  const [options,setOptions] = useState<Teacher[]>();
  const [teacher,setTeacher] = useState<Teacher>();
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  async function load() {
    setBusy(true); setError(""); setTeacher(undefined);
    try { setOptions(await candidates(row)); }
    catch(e) { setError(errorText(e)); }
    finally { setBusy(false); }
  }
  async function confirm() {
    if (!teacher || busy) return;
    setBusy(true); setError("");
    try { await assign(row,teacher); }
    catch(e) { setError(errorText(e)); setOptions(undefined); setTeacher(undefined); }
    finally { setBusy(false); }
  }
  const d = row.when.slice(0,10);
  return <article>
    <div className="tm-request">
      <strong>{row.name}</strong>
      <span>{row.office}办公室</span>
      <span>{format(d)} {wdOf(d)}　{timeRange(row.when.slice(11,16))}</span>
      {options ? <button disabled={busy} onClick={()=>setOptions(undefined)}>收起</button> :
        <button disabled={busy} onClick={load}>{busy?"加载中…":"分配老师"} <ChevronRight size={15}/></button>}
    </div>
    {options && <div className="tm-choices">
      {!options.length ? <p>当前没有可接待这场测评的老师，请核对排班。</p> :
        <><span>选择老师</span>{options.map(t=><button key={t.id} disabled={busy}
          aria-pressed={teacher?.id===t.id} onClick={()=>setTeacher(t)}>{t.name} · {t.level}</button>)}
          <button className="tm-confirm" disabled={!teacher||busy} onClick={confirm}>{busy?"分配中…":"确认分配"}</button></>}
    </div>}
    {error && <p role="alert">{error}</p>}
  </article>;
}
