import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, Check, ChevronDown, ChevronRight, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { errorText, getJSON, postJSON } from "@/lib/api";
import "./oral-admin.css";

const api="/api/institute/oral";
const labels={pending:"待转写",draft:"待初评",graded:"待复核",retake:"需重录",final:"已终评"};
type State=keyof typeof labels;
type Row={id:number;uid:number;name:string;paper:number;code:string;attempt:number;state:State;
  final:number|null;duration:number;submitted:string};
type Question={code:string;question:string;extra:string;key:string};
type Review={items:{quote:string;score:number;reason:string}[];total:number;
  flag:string;feedback:string;followup:string;model:string;version:string};
type Detail=Row & {revision:number;transcript:string;seconds:number|null;assessment:Review|null;
  question:Question & {rubric:string};reason:string;breakdown:number[]|null};
type Dashboard={milestones:Record<number,string[]>;rows:Row[];current:number;paper:number;papers:Record<number,string[]>;bank:Question[];rubric:string};
const aspects=["资料与量尺","跨项关联","替代解释与证据权重","补充材料与判断修订","验证方法与结论范围"];
const duration=(n:number)=>Math.floor(n/60)+":"+String(n%60).padStart(2,"0");
const total=(scores:number[])=>scores.reduce((a,b)=>a+b,0);
const paperName=(id:number)=>id?"试卷 "+id:"默认卷";
const groups=["量尺与参照","情绪与自评","关系与动力","精力与条件","认知与学科","职业兴趣","能力自评","价值观","判断修订","四维综合"];

function Prompt({q}:{q:Question}){
  return <div className="oa-prompt">
    <p>{q.question}</p><p><b>补充材料　</b>{q.extra}</p>
    <details><summary>本题阅卷要点 <ChevronDown size={15}/></summary><p>{q.key}</p></details>
  </div>;
}

function Mark({id,close,changed}:{id:number;close:()=>void;changed:(d:Detail)=>void}){
  const [data,set]=useState<Detail>();
  const [error,fail]=useState("");
  const [busy,wait]=useState("");
  const [text,write]=useState("");
  const source=useRef<HTMLTextAreaElement>(null);
  function locate(quote:string){
    const el=source.current;
    const start=text.indexOf(quote);
    if(!el||start<0)return;
    el.focus({preventScroll:true});
    el.setSelectionRange(start,start+quote.length);
    el.scrollIntoView({block:"center",behavior:"smooth"});
  }
  const [seconds,time]=useState("");
  const [checked,check]=useState(false);
  const [reason,note]=useState("");
  const [scores,rate]=useState<number[]>([]);
  const path=api+"/reviews/"+id;
  function load(d:Detail){
    set(d);write(d.transcript);note(d.reason);
    if(d.seconds)time(String(d.seconds));
    rate(d.breakdown||d.assessment?.items.map(i=>i.score)||[]);
  }
  useEffect(()=>{let live=true;
    getJSON<Detail>(path).then(d=>{if(live)load(d)}).catch(e=>{if(live)fail(errorText(e))});
    return ()=>{live=false};
  },[path]);
  const dirty=!!data&&(text!==data.transcript||reason!==data.reason||(!data.breakdown&&!!data.assessment&&scores.some((s,i)=>s!==data.assessment!.items[i].score)));
  useEffect(()=>{
    if(!dirty&&!busy)return;
    const warn=(e:BeforeUnloadEvent)=>{e.preventDefault();e.returnValue=true};
    window.addEventListener("beforeunload",warn);
    return ()=>window.removeEventListener("beforeunload",warn);
  },[dirty,busy]);
  async function act(action:string){
    if(!data||busy)return;
    if(action==="transcribe"&&!window.confirm("将本题录音提交至百炼语音服务生成转写草稿，确认继续？"))return;
    if(action==="retake"&&!window.confirm("确认退回本次作答？原记录将保留，学员需重新录制。"))return;
    if(action==="final"&&!window.confirm("确认本题终评为 "+total(scores)+" / 10？确认后本次记录将锁定。"))return;
    fail("");wait(action);
    try {
      const d=await postJSON<Detail>(path+"/"+action,{revision:data.revision,transcript:text,seconds:Number(seconds),checked,scores,reason});
      load(d);changed(d);
      if(action==="grade") document.getElementById("oa-score-start")?.scrollIntoView({block:"start"});
    } catch(e){fail(errorText(e))}finally{wait("")}
  }
  const ai=data?.assessment;
  const locked=data?.state==="final"||data?.state==="retake";
  const ok=!!data&&Number.isInteger(Number(seconds))&&Number(seconds)>=180&&Number(seconds)<=data.duration;
  return <>
    <button disabled={!!busy} className="oa-back" onClick={()=>{if(!dirty||window.confirm("尚有未保存内容，确认返回？"))close()}}><ArrowLeft size={15}/>阅卷列表</button>
    {error&&<p role="alert">{error}</p>}
    {data&&<>
      <header><div><p className="oa-label">{paperName(data.paper)}　/　{data.code}　/　第 {data.attempt} 次</p>
        <h1>{data.name} <span>· {labels[data.state]}</span></h1></div>
        <details className="oa-guide"><summary>评分量表 <ChevronDown size={15}/></summary><p>{data.question.rubric}</p></details>
      </header>
      <div className="oa-columns">
        <section>
          <h2>题目与录音</h2><Prompt q={data.question}/>
          <audio aria-label="考生原音" src={path+"/audio"} controls preload="metadata"/>
          <p className="oa-help">录音 {duration(data.duration)}　·　{data.duration} 秒</p>
          <div className="oa-line"><h2>转写稿</h2>
            {!locked&&!ai&&!data.transcript&&!text&&<Button disabled={!!busy} variant="outline" onClick={()=>act("transcribe")}>自动转写</Button>}
          </div>
          <textarea ref={source} aria-label="转写稿" rows={12} value={text} disabled={!!busy} readOnly={locked||!!ai}
            onChange={e=>{write(e.target.value);check(false)}} placeholder="可粘贴去标识转写稿，或使用自动转写。回听校对数字、比较对象及否定词。"/>
          {!ai&&!locked&&<div className="oa-line"><small>{data.transcript===text&&text?"已保存草稿":"校对不改变考生原意"}</small>
            <Button variant="outline" disabled={!!busy||!text.trim()||text===data.transcript} onClick={()=>act("save")}>保存草稿</Button></div>}
        </section>
        <section id="oa-score-start">
        {ai?<>
          <div className="oa-line"><h2>AI 初评</h2><strong>{ai.total} / 10</strong></div>
          <p className="oa-help">{ai.model}　·　{ai.version}　·　有效作答 {data.seconds} 秒</p>
          {ai.flag&&<p role="alert">需回听　{ai.flag}</p>}
          {ai.items.map((item,i)=><div className="oa-score" key={i}>
            <div className="oa-line"><b>{i+1}　{aspects[i]}</b><b>{item.score} / 2</b></div>
            <blockquote>{item.quote?<button onClick={()=>locate(item.quote)}>{item.quote}<small>定位原文 ↗</small></button>:"未找到作答依据"}</blockquote>
            <p>{item.reason}</p>
            {data.state!=="retake"&&<label>终评
              <select aria-label={aspects[i]+"终评"} disabled={locked||!!busy} value={scores[i]} onChange={e=>rate(scores.map((s,k)=>k===i?Number(e.target.value):s))}>
                {[0,1,2].map(x=><option key={x} value={x}>{x} 分</option>)}
              </select></label>}
          </div>)}
          <h3>带教反馈</h3><p>{ai.feedback}</p>
          <h3>建议追问</h3><p>{ai.followup}</p>
          {data.state!=="retake"&&<div className="oa-line"><h2>终评</h2><strong>{total(scores)} / 10</strong></div>}
        </>:!locked&&<>
          <h2>有效作答核实</h2>
          <p className="oa-help">逐题回听。扣除读题、长时间无声和无关内容。有效作答不足 180 秒，请写明原因并退回重录。</p>
          <label>有效秒数<input type="number" min={180} max={data.duration} value={seconds} disabled={!!busy}
            onChange={e=>{time(e.target.value);check(false)}} /></label>
          {seconds&&!ok&&<p role="alert">需在 180 至 {data.duration} 秒之间。</p>}
          <label><input type="checkbox" checked={checked} disabled={!!busy} onChange={e=>check(e.target.checked)}/>已核实有效时长及完整转写，已去除身份信息</label>
          <p className="oa-help">初评会向百炼发送本题、评分依据及已核对的转写稿。初评后锁定转写，终评由管理员确认。</p>
          <Button disabled={!!busy||!ok||!checked||!text.trim()} onClick={()=>act("grade")}>按量表进行 AI 初评</Button>
        </>}
        {locked?<><h3>{labels[data.state]}</h3><p>{data.reason||"保留初评分数"}</p></>:<>
          <h3>复核意见</h3>
          <textarea aria-label="复核意见" rows={3} value={reason} disabled={!!busy} onChange={e=>note(e.target.value)}
            placeholder="调整分数、处理复核标记或退回重录时必填"/>
          <div className="oa-line">
            <Button disabled={!!busy||!reason.trim()} variant="outline" onClick={()=>act("retake")}>退回重录</Button>
            {ai&&<Button disabled={!!busy} onClick={()=>act("final")}>确认终评</Button>}
          </div>
        </>}
        {busy&&<p role="status">{busy==="grade"?"正在逐项核对转写证据…":busy==="transcribe"?"正在转写录音…":"正在保存…"}</p>}
        {error&&<p role="alert">{error}</p>}
        </section>
      </div>
    </>}
  </>;
}

function Compose({data,published}:{data:Dashboard;published:(p:number)=>void}){
  const [codes,choose]=useState(data.papers[data.current]);
  const [group,filter]=useState("A");
  const [error,fail]=useState("");
  const [busy,wait]=useState(false);
  function toggle(code:string){
    choose(codes.includes(code)?codes.filter(c=>c!==code):[...codes,code]);
  }
  async function publish(){
    if(!window.confirm("发布 "+codes.length+" 题给当前工作区全部学员？旧卷将停止接收提交，历史作答保留。"))return;
    wait(true);fail("");
    try {
      const d=await postJSON<{paper:number}>(api+"/paper",{codes,current:data.current});
      published(d.paper);
    } catch(e){fail(errorText(e))}finally{wait(false)}
  }
  return <>
    <div className="oa-line"><h2>已选 {codes.length} 题 · 至少 {codes.length*3} 分钟</h2>
      <Button variant="outline" onClick={()=>choose([])}>清空选择</Button></div>
    <div className="oa-picks">{codes.map(c=><button key={c} onClick={()=>toggle(c)}>{c}　×</button>)}</div>
    <div className="oa-line"><select aria-label="题库分组" value={group} onChange={e=>filter(e.target.value)}>
      {groups.map((g,i)=><option key={i} value={String.fromCharCode(65+i)}>{String.fromCharCode(65+i)}　{g}</option>)}
    </select><Button disabled={!codes.length||busy} onClick={publish}>发布为新试卷</Button></div>
    {error&&<p role="alert">{error}</p>}
    {data.bank.filter(q=>q.code.startsWith(group)).map(q=><div key={q.code} className="oa-select">
      <button aria-pressed={codes.includes(q.code)} onClick={()=>toggle(q.code)}>{codes.includes(q.code)&&<Check size={14}/>}{q.code}</button>
      <Prompt q={q}/>
    </div>)}
  </>;
}

export default function OralAdmin(){
  const [id,select]=useState(0);
  const [tab,switchTab]=useState(0);
  const [data,set]=useState<Dashboard>();
  const [paper,pick]=useState<number>();
  const [refresh,reload]=useState(0);
  const [error,fail]=useState("");
  const [search,query]=useState("");
  useEffect(()=>{
    let live=true;
    fail("");set(undefined);
    getJSON<Dashboard>(api+"/reviews"+(paper===undefined?"":"?paper="+paper))
      .then(d=>{if(live)set(d)}).catch(e=>{if(live)fail(errorText(e))});
    return ()=>{live=false};
  },[paper,refresh]);
  function move(){
    select(0);switchTab(0);reload(n=>n+1);
  }
  async function approve(uid:number, name:string, paper:number){
    if(!window.confirm("确认 "+name+" 的测验通过并开放实践记录？账号级别仍由 L3 在账号管理中设置。"))return;
    try{
      await postJSON(api+"/approve/"+uid,{paper});
      reload(n=>n+1);
    }catch(e){window.alert(errorText(e))}
  }
  const candidates=new Map<number,Row[]>();
  for(const r of data?.rows||[]){
    if(!candidates.has(r.uid))candidates.set(r.uid,[]);
    candidates.get(r.uid)!.push(r);
  }
  return <div className="oa">
    {id?<Mark key={id} id={id} close={move} changed={d=>set(old=>old&&({...old,rows:old.rows.map(r=>r.id===id?d:r)}))}/>:
    <>
      <Link to="/institute" className="oa-back"><ArrowLeft size={15}/>研究院总览</Link>
      <header><div><p className="oa-label">Family Institute　/　Y4</p><h1>L2 口试阅卷</h1></div>
        <Button variant="outline" onClick={()=>reload(n=>n+1)}><RefreshCw size={16}/>刷新</Button>
      </header>
      <nav>{["学员答卷","题库选卷","评分量表"].map((l,i)=><button key={i} onClick={()=>switchTab(i)} aria-pressed={i===tab}>{l}</button>)}</nav>
      {error?<p role="alert">{error}</p>:!data?<p role="status">正在加载…</p>:
       tab===1?<Compose data={data} published={p=>{pick(p);query("");move()}}/>:
       tab===2?<p className="oa-scale">{data.rubric}</p>:
       <>
       <div className="oa-line">
         <select aria-label="选择试卷" value={data.paper} onChange={e=>pick(Number(e.target.value))}>
           {Object.keys(data.papers).reverse().map(id=><option value={id} key={id}>{paperName(+id)} · {data.papers[+id].length} 题 {+id===data.current?"（当前）":""}</option>)}
         </select>
         <input type="search" aria-label="搜索学员" placeholder="搜索姓名或账号编号" value={search} onChange={e=>query(e.target.value)}/>
       </div>
       <p className="oa-help">按题查看原音及 AI 初评。每题以最近一次提交为准，全部终评后汇总。{data.papers[data.paper].join(" · ")}</p>
       {!data.rows.length?<p className="oa-empty">本卷暂无提交。学员在「L2 成长之路」中录满 3 分钟后，可逐题提交。</p>:
         !Array.from(candidates.values()).some(rows=>(rows[0].name+" "+rows[0].uid).includes(search.trim()))&&<p>未找到学员。</p>}
       {Array.from(candidates.entries()).map(([uid,rows])=>{
         if(!(rows[0].name+" "+uid).includes(search.trim()))return null;
         const codes=data.papers[data.paper];
         const last=codes.map(c=>rows.find(r=>r.code===c));
         const scores=last.flatMap(r=>r?.final!=null?[r.final]:[]);
         const marks=data.milestones[uid]||[];
         return <section key={uid} className="oa-person">
           <div className="oa-line"><h2>{rows[0].name} <small>#{uid}</small></h2>
             {scores.length===codes.length?<strong>{+(total(scores)*10/codes.length).toFixed(2)} / 100　<small>最低单题 {Math.min(...scores)} 分</small></strong>:
               <span>已交 {last.filter(r=>r&&r.state!=="retake").length}/{codes.length}　终评 {scores.length}/{codes.length}</span>}</div>
           {marks.includes("passed")?<div className="oa-line">
             <span>测验已通过 · 录像{marks.includes("video")?"已看":"待看"} · 实践 {marks.filter(m=>m.startsWith("session-")).length}/10 场 · 模拟解读{marks.includes("mock")?"已完成":"待完成"}</span>
             <Link className="underline" to="/users">账号管理</Link>
           </div>:scores.length===codes.length&&<Button onClick={()=>approve(uid,rows[0].name,data.paper)}>确认测验通过</Button>}
           {rows.map(r=><button className="oa-row" key={r.id} onClick={()=>{select(r.id);window.scrollTo(0,0)}}>
             <b>{r.code}</b><span>第 {r.attempt} 次</span><span>{duration(r.duration)}</span>
             <time>{new Date(r.submitted).toLocaleString("zh-CN")}</time>
             <span>{labels[r.state]} {r.final!==null?r.final+"/10":""}</span><ChevronRight size={16}/>
           </button>)}
         </section>
       })}
       </>}
    </>}
  </div>;
}
