import { useEffect, useMemo, useState } from "react";
import { NextSteps, ReadingIntro, Unlock } from "@/pages/Learning";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { ArrowDownToLine, ArrowLeft, ArrowRight, BookOpen, Check, ChevronDown, ChevronRight, CircleCheck, LockKeyhole, Mic, RefreshCw, Search, X } from "lucide-react";
import { errorText, getJSON, putJSON } from "@/lib/api";
import { useBoot } from "@/lib/boot";
import OralPractice from "./OralPractice";
import "./training.css";
import "./journey.css";
import FieldGuide from "./FieldGuide";

type Exam = {paper:number;codes:string[];states:Record<string,string>;marks:string[]};
type Materials = {faq:string;reference:string;oral:string;exam:Exam};
type Section = {title:string;body:string;id:string};
type Study = {marks:string[];pending:boolean;toggle:(key:string)=>Promise<boolean>};
type Page = "handbook"|"journey"|"calendar";
const no=(n:number)=>String(n).padStart(2,"0");
const readingPath=(ref:boolean,section:number)=> (ref?"/journey?view=book&":"/handbook?")+"chapter="+section;
const quiz="/journey?view=quiz";
const localReview=document.querySelector<HTMLMetaElement>('meta[name="local-quiz-review"]')?.content;
const faqPath="/handbook?view=questions";
const api="/api/institute/training/y4";

// Index the supplied text instead of copying its contents into the public JS bundle.
function readingId(text:string,ref=false) {
  let hash=0;
  for(let i=0;i<text.length;i++) hash=(Math.imul(hash,31)+text.charCodeAt(i))>>>0;
  return (ref?"reference-":"faq-")+hash.toString(16).padStart(8,"0");
}

function chapters(text:string,ref:boolean):Section[]{
  // Preserve the source text for the same progress IDs as staff_learning.chapter_ids.
  const [intro,...parts]=text.split(/^(?=(?:[一二三四五六七八九十]+|第[一二三四五六七八九十]+章)　.+$)/m);
  return parts.map((part,i)=>{
    const raw=i===0?intro+part:part;
    const [heading,...lines]=part.split("\n");
    // The opening L1 responsibility statement belongs above section 1.1.
    if(i===0) lines.unshift(...intro.trim().split("\n").slice(1));
    return {title:heading.replace(/^[^　]+　/,""),body:lines.join("\n").trim(),
      id:readingId(raw,ref)};
  });
}

function download(content:string, title:string) {
  const url=URL.createObjectURL(new Blob([content],{type:"text/plain;charset=utf-8"}));
  const a=document.createElement("a");
  a.href=url;a.download="Y4 "+title+".txt";a.click();
  setTimeout(()=>URL.revokeObjectURL(url),30000);
}

function Prose({text,match}:{text:string;match?:number}){
  return <div className="y4-prose">{text.trim().split(/\n+/).map((line,i)=>{
    const s=line.trim();
    const id=match===i+1?"learn-match":undefined;
    const bullet=/^[•◦]/.test(s);
    if(!bullet && (/^\d+\.\d+　/.test(s) || (!/[。？！，“”　]/.test(s) && s.length<45)))
      return <h3 id={id} key={i}>{s}</h3>;
    const body=bullet?s.slice(1).trim():s;
    const label=body.match(/^(?:[RIASEC]　)?[^　。！？，]{1,20}(?=　| ：)/)?.[0];
    return <p id={id} className={bullet?(s.startsWith("◦")?"y4-bullet y4-subitem":"y4-bullet"):undefined} key={i}>
      {label?<><strong>{label}</strong>{body.slice(label.length)}</>:body}
    </p>;
  })}</div>;
}

function Wheat({stems=5}:{stems?:number}){
  return <svg className="learn-field" viewBox="0 0 360 138" fill="currentColor" aria-hidden="true">
    {Array.from({length:stems},(_,i)=><g key={i} transform={"translate("+i*73+" "+(4-i)*25+")"}>
      {[0,1,2,3].filter(k=>(4-i)*25+k*36<134).map(k=><path key={k} transform={"translate(0 "+k*36+")"} d="M0 0Q33 0 33 33Q0 33 0 0M69 0Q36 0 36 33Q69 33 69 0"/>)}
    </g>)}
  </svg>;
}

function questionGroups(text:string) {
  const appendix=text.split(/^附录　家长与学生常见问题$/m)[1]||"";
  const [parents,students=""]=appendix.split(/^学生问答$/m);
  return [parents,students].map((group,index)=>{
    const section=index?"学生问答":"家长问答";
    const questions=group.trim().split(/^(?=\d+　)/m).filter(Boolean).map(item=>{
      const [heading,...lines]=item.trim().split("\n");
      const [num,...title]=heading.split("　");
      return {section,num,title:title.join("　").replace(/^“(.*)”$/,"$1"),body:lines.join("\n"),id:readingId("qa:"+item.trim())};
    });
    return {section,questions};
  });
}

type Question=ReturnType<typeof questionGroups>[number]["questions"][number];

function QuestionReader({items,study,unread}:{items:Question[];study:Study;unread:number}) {
  const [review,select]=useState<number>();
  const next=items.findIndex(item=>!study.marks.includes(item.id));
  const index=review??next;
  const item=items[index];
  const count=items.filter(q=>study.marks.includes(q.id)).length;
  useEffect(()=>{
    const heading=document.getElementById("qa-heading");
    heading?.focus({preventScroll:true});
    if(heading && heading.getBoundingClientRect().top<0)
      heading.closest("article")?.scrollIntoView({block:"start"});
  },[index]);
  if(!items.length)return <p role="alert">问答未能载入，请刷新页面重试。</p>;
  if(!item)return <>
    <h2 id="qa-heading" tabIndex={-1}>已读完全部 {count} 条问答</h2>
    <div className="learn-page-end">
      {unread<0?<Unlock action="handbook"/>:<Link className="learn-primary" to={readingPath(false,unread)}>继续阅读第 {unread+1} 节<ArrowRight size={17}/></Link>}
    </div>
  </>;
  return <div className="qa-reader">
    <div className="learn-progress">{item.section} · 已读 {count} / {items.length}
      <progress value={count} max={items.length} aria-label="问答阅读进度"/>
    </div>
    <h2 id="qa-heading" tabIndex={-1}>{item.title}</h2>
    <div className="y4-prose">{item.body.split(/\n+/).map((line,i)=><p key={i}>{line}</p>)}</div>
    <div className="learn-page-end">
      {index>0&&<button className="qa-prev" disabled={study.pending} onClick={()=>select(index-1)}><ArrowLeft size={16}/>上一条</button>}
      <div className="fi-read-next"><button className="learn-primary" disabled={study.pending}
        onClick={()=>review!==undefined?select(undefined):study.toggle(item.id)}>
        {study.pending?"正在保存…":review!==undefined?"继续阅读":count+1===items.length?"确认已读":"已读，下一条"}<ArrowRight size={17}/>
      </button></div>
    </div>
  </div>;
}

function Questions({text,quick=false}:{text:string;quick?:boolean}) {
  const [search,setSearch]=useState("");
  const [who,filter]=useState("");
  const term=search.trim().toLowerCase();
  const results=questionGroups(text).map(({section,questions})=>({
    section,questions:questions.filter(q=>quick&&!term ? ["13","16","17","26","27","29"].includes(q.num)
      : section.startsWith(who)&&(section+q.num+q.title+q.body).toLowerCase().includes(term))
  }));
  const count=results.reduce((n,g)=>n+g.questions.length,0);
  return <>
    {quick?<div className="field-faq-title"><h2>现场问答</h2><Link to={faqPath}>全部问答<ArrowRight size={16}/></Link></div>:<h2>现场问答</h2>}
    <div className="y4-search"><Search size={19}/><input type="search" aria-label="搜索问答" value={search}
      placeholder={quick?"搜索全部问答，如计时、翻译":"搜索问题或回答，如年级、计时"} onChange={e=>setSearch(e.target.value)}/>
      {term&&<button aria-label="清除搜索" onClick={()=>setSearch("")}><X size={17}/></button>}
    </div>
    {!quick&&<div className="learn-filter">{["","家长","学生"].map(t=><button key={t} aria-pressed={who===t} onClick={()=>filter(t)}>{t||"全部"}</button>)}<span aria-live="polite">{count} 条问答</span></div>}
    {!count && <p>没有找到相关问答。<button className="y4-link" onClick={()=>{setSearch("");filter("")}}>{quick?"返回常见问题":"查看全部"}</button></p>}
    {results.map(({section,questions})=>questions.length>0 && <section key={section} className="y4-faq">
      {!quick&&<h3>{section.trim()}</h3>}
      {questions.map(({id,num,title,body})=><details key={id}>
        <summary><small>{quick?section.slice(0,2):num.padStart(2,"0")}</small>{title}<ChevronDown size={17}/></summary>
        <Prose text={body}/>
      </details>)}
    </section>)}
  </>;
}

function Book({refBook,sections,study,text,questions}:{refBook:boolean;sections:Section[];study:Study;text:string;questions:boolean}){
  const {search}=useLocation();
  const [query,find]=useState("");
  const params=new URLSearchParams(search);
  const {learning}=useBoot();
  const navigate=useNavigate();
  const guided=learning && !(refBook?learning.quiz:learning.handbook);
  const items=useMemo(()=>refBook?[]:questionGroups(text).flatMap(g=>g.questions),[text,refBook]);
  const qaRead=items.filter(q=>study.marks.includes(q.id)).length;
  const needsQA=!refBook&&(!items.length||qaRead<items.length);
  const unread=sections.findIndex(s=>!study.marks.includes(s.id));
  const [resume]=useState(()=>guided && unread>=0 ? unread : 0);
  const index=Number(params.get("chapter")??resume);
  const match=Number(params.get("line")??-1);
  const chapter=sections[index]||sections[0];
  const current=sections.indexOf(chapter);
  const done=study.marks.includes(chapter.id);
  const title=refBook?"L2 测评解读须知":"L1 测评师手册";
  const count=sections.filter(c=>study.marks.includes(c.id)).length;
  const action=refBook?"/journey":faqPath;
  const term=query.trim().toLowerCase();
  const hits=term ? sections.flatMap((c,i)=>[c.title,...c.body.split(/\n+/)]
    .flatMap((line,j)=>line.toLowerCase().includes(term)?[{line,i,j}]:[])) : [];
  useEffect(()=>{
    if(term)return;
    const frame=requestAnimationFrame(()=>{
      if(guided&&search&&!questions)document.querySelector<HTMLElement>(".learn-book article")?.focus({preventScroll:true});
      const found=document.getElementById("learn-match");
      if(found) found.scrollIntoView({block:"center"});
      else if(search&&window.matchMedia("(max-width:830px)").matches)
        document.querySelector(".learn-book article")?.scrollIntoView({block:"start"});
    });
    return ()=>cancelAnimationFrame(frame);
  },[search,term,guided,questions]);
  async function advance(){
    if(!done && !(await study.toggle(chapter.id)))return;
    const next=sections.findIndex(s=>s.id!==chapter.id&&!study.marks.includes(s.id));
    if(next>=0)navigate(readingPath(refBook,next));
    else if(needsQA)navigate(faqPath);
    else requestAnimationFrame(()=>document.querySelector<HTMLButtonElement>(".learn-page-end .fi-action button")?.focus());
  }
  return <>
    {guided&&!search&&<ReadingIntro reference={refBook} section={unread} questionsLeft={needsQA?items.length-qaRead:0}><Wheat/></ReadingIntro>}
    <div className="learn-book">
    <aside>
      {!refBook&&learning?.handbook&&<Link to="/handbook" className="learn-back"><ArrowLeft size={16}/>现场速查</Link>}
      {refBook&&!guided&&<Link to="/journey" className="learn-back"><ArrowLeft size={16}/>成长之路</Link>}
      <h1>{title}</h1>
      <div className="learn-progress">已读 {count} / {sections.length} 节 <progress value={count} max={sections.length}/></div>
      <nav className="learn-index" aria-label="章节目录">{sections.map((s,i)=>
        <Link key={s.id} to={readingPath(refBook,i)} onClick={()=>find("")} aria-current={!questions&&i===current&&!term?"page":undefined}>
          <span>{no(i+1)}</span>{s.title}{study.marks.includes(s.id)&&<Check aria-label="已读" size={15}/>}
        </Link>)}
        {!refBook&&<Link to={faqPath} aria-current={questions?"page":undefined} onClick={()=>find("")}><Search size={16}/>现场问答{guided&&<span>{qaRead}/{items.length}</span>}</Link>}
      </nav>
      <button className="learn-download" onClick={()=>download(text,title)}><ArrowDownToLine size={15}/>下载文字版</button>
    </aside>
    <article tabIndex={-1}>
      {questions?(guided?<QuestionReader items={items} study={study} unread={unread}/>:<Questions text={text}/>):<>
        <div className="learn-tools"><span>第 {current+1} 节　/　共 {sections.length} 节</span>
          <label><Search size={16}/><input value={query} onChange={e=>find(e.target.value)} aria-label="搜索章节正文" type="search" placeholder="搜索全文"/></label>
        </div>
        {term?<div className="learn-hits"><h2>找到 {hits.length} 处</h2>
          {hits.map(({line,i,j},n)=><Link key={n} to={readingPath(refBook,i)+"&line="+j} onClick={()=>find("")}><b>{sections[i].title}</b>{line}</Link>)}
          <button className="y4-link" onClick={()=>find("")}>返回阅读</button></div>:<>
          <h2 id={match===0?"learn-match":undefined}>{chapter.title}</h2>
          <Prose text={chapter.body} match={match}/>
          <div className="learn-page-end">
            {guided ? unread===-1 ? (needsQA
              ? <Link className="learn-primary" to={faqPath}>继续阅读现场问答<ArrowRight size={17}/></Link>
              : <Unlock action={refBook?"quiz":"handbook"}/>) :
              <div className="fi-read-next"><button className="learn-primary" disabled={study.pending} onClick={advance}>
                {study.pending?"正在保存…":done?"继续阅读":count+1===sections.length?(needsQA?"读完本节，进入问答":"标为已读"):"读完本节，继续"}<ArrowRight size={17}/>
              </button></div> : <>
            <button disabled={study.pending} aria-pressed={done} onClick={()=>study.toggle(chapter.id)}>
              <CircleCheck size={17}/>{done?"已读 · 撤销":"标为已读"}</button>
            <Link to={current+1<sections.length?readingPath(refBook,current+1):action}>
              {current+1<sections.length?"下一节":refBook?"返回成长之路":"查看现场问答"} <ArrowRight size={17}/></Link>
            </>}
          </div>
        </>}
      </>}
    </article>
  </div></>;
}

function Journey({exam,sections,study,refresh}:{exam:Exam;sections:Section[];study:Study;refresh:()=>Promise<boolean>}){
  const [refreshed,showTime]=useState("");
  const {user}=useBoot();
  const {codes,states}=exam;
  const read=sections.filter(c=>study.marks.includes(c.id)).length;
  const marked=(key:string)=>study.marks.includes(key);
  const passed=marked("passed");
  const submitted=codes.filter(c=>states[c]&&states[c]!=="retake").length;
  const retake=codes.filter(c=>states[c]==="retake").length;
  const reviewed=codes.filter(c=>states[c]==="final").length;
  const sessions=Array.from({length:10},(_,i)=>"session-"+(i+1));
  const attended=sessions.filter(marked).length;
  const practiceDone=marked("video")&&attended===10&&marked("mock");
  const practice=[["video","观看解读会录像","跟随带教观察如何从报告中的证据展开对话。"],
    ["sessions","参加真实解读会","参加 10 场解读会，每完成一场就在这里记录。"],
    ["mock","模拟解读","选择带教提供的案例，完成一次 15 分钟的模拟解读。"]];
  return <>
    <div className="learn-hero">
      <div><h1>L2 成长之路</h1><p>从主持测评到独立解读。学习四维报告，完成测验，再跟随带教实践。</p></div>
      <Wheat/>
    </div>
    <div className="learn-journey">
      <div className="learn-list">
        <h2>学习与实践</h2>
        <Link className="learn-step" to={readingPath(true,Math.max(0,sections.findIndex(s=>!marked(s.id))))}>
          <em>01</em><div><h3>研读《Y4 测评解读须知》</h3><p>心力、精力、学习力与生涯力</p></div>
          <span>{read===sections.length?"已读完":read+" / "+sections.length+" 节"}</span><ChevronRight size={17}/>
        </Link>
        <Link className="learn-step" to={quiz}>
          <em>02</em><div><h3>L2 认证测验</h3><p>逐题录音，提交给带教复核</p></div>
          <span>{passed?"已通过":retake?"需重录":submitted===codes.length?"待确认":submitted?"作答中":"未开始"}</span><ChevronRight size={17}/>
        </Link>
        {user.role==="L1"&&!passed&&!localReview ?
          <div className="learn-step"><em>03</em><h3>后续课程</h3><span>待更新</span><LockKeyhole size={16}/></div> : <>
        {!passed&&<div className="learn-unlock"><LockKeyhole size={14}/>带教确认测验通过后，可记录以下实践</div>}
        {practice.map(([id,title,desc],i)=>
          <details key={id} className="learn-practice"><summary className="learn-step">
            <em>{no(i+3)}</em><div><h3>{title}</h3></div>
            <span>{id==="sessions"?attended+" / 10 场":marked(id)?"已完成":id==="mock"?"15 分钟":""}</span><ChevronDown size={17}/>
          </summary>
          <div><p>{desc}</p>
            {passed&&(id==="sessions"?<div className="learn-count">{sessions.map((s,j)=><button key={s} disabled={study.pending} aria-label={"第 "+(j+1)+" 场"} aria-pressed={marked(s)} onClick={()=>study.toggle(s)}>{j+1}</button>)}</div>:
              <button disabled={study.pending} className="y4-link" onClick={()=>study.toggle(id)}>{marked(id)?"撤销完成":"记录完成"}</button>)}
          </div></details>)}
        <div className="learn-step learn-end"><em>06</em><div><h3>L2 认证</h3><p>{user.role==="L2"?"当前账号已是 L2。":practiceDone?"请联系 L3 核对实践记录并确认认证。":"带教核对测验和实践记录后，由 L3 确认资格。"}</p></div></div>
        </>}
      </div>
      <aside className="learn-focus">
        <div className="learn-label"><Mic size={17}/>Y4　/　口试
          <button aria-label="刷新测验进度" title="刷新测验进度" disabled={study.pending} onClick={async()=>{
            if(await refresh()) showTime(new Date().toLocaleTimeString("zh-CN",{hour:"2-digit",minute:"2-digit"}));
          }}><span aria-live="polite">{refreshed?refreshed+" 已更新":"刷新进度"}</span><RefreshCw size={14}/></button>
        </div>
        <h2>{passed?"测验已通过":retake?"有题目需要重录":submitted===codes.length?"已提交全部录音":"L2 认证测验"}</h2>
        <p>{passed?"现在可以和带教安排观摩与模拟解读。":submitted===codes.length?"带教完成复核后，会在这里更新结果。":"每题至少 3 分钟，可分次完成。提交后自动保存。"}</p>
        <div className="learn-meter"><strong>{submitted} <small>/ {codes.length} 题已提交</small></strong><span>{reviewed} 题已复核</span></div>
        <div className="learn-bars" aria-hidden="true">{codes.map(c=><i key={c} data-state={states[c]}/>)}</div>
        <Link className="learn-primary" to={quiz}>{retake?"查看重录题目":passed||submitted===codes.length?"查看答卷":submitted?"继续测验":"开始测验"}<ArrowRight size={19}/></Link>
        {localReview&&<a className="learn-book-link" href={localReview}>本机审题 · 36 道简答题 <ArrowRight size={16}/></a>}
        <Link className="learn-book-link" to={readingPath(true,0)}><BookOpen size={16}/>查阅测评解读须知</Link>
      </aside>
    </div>
  </>;
}

export default function Training({page}:{page:Page}){
  const [texts,set]=useState<Materials>();
  const [error,fail]=useState("");
  const [retry,reload]=useState(0);
  const [busy,setBusy]=useState(false);
  const [pending,wait]=useState(false);
  const {search}=useLocation();
  const params=new URLSearchParams(search);
  const view=params.get("view");
  const active=page!=="calendar";
  const {learning}=useBoot();
  const ready=page==="handbook"&&view==="ready"&&!!learning?.handbook;
  const invite=page==="journey"&&learning?.enrolled===false;
  const desk=page==="handbook"&&learning?.handbook&&!view&&!params.has("chapter");
  const reading=page==="handbook"?!ready&&!desk:page==="journey"&&!invite&&(view==="book"||learning?.quiz===false);
  const testing=page==="journey"&&view==="quiz"&&learning?.quiz!==false;
  const manual=useMemo(()=>chapters((texts?.faq||"").split("附录　家长")[0],false),[texts?.faq]);
  const reference=useMemo(()=>chapters(texts?.reference||"",true),[texts?.reference]);
  useEffect(()=>{
    let live=true;
    getJSON<Materials>(api).then(d=>{if(live)set(d)}).catch(e=>{if(live)fail(errorText(e))});
    return ()=>{live=false};
  },[retry]);
  async function refresh(){
    if(!texts||pending||busy)return false;
    wait(true);fail("");
    try{
      const latest=await getJSON<Materials>(api);
      if(latest.exam.paper!==texts.exam.paper || latest.oral!==texts.oral){
        fail("试卷已更新。请先下载未提交的录音，再重新载入页面。");
        return false;
      }
      set(latest);
      return true;
    }catch(e){fail(errorText(e,"刷新失败，请重试。"));return false}
    finally{wait(false)}
  }
  async function toggle(step:string){
    if(pending||!texts)return false;
    wait(true);fail("");
    try{
      const result=await putJSON<{marks:string[]}>("/api/institute/oral/progress",{step,done:!texts.exam.marks.includes(step)});
      set(d=>d&&({...d,exam:{...d.exam,marks:result.marks}}));return true;
    }catch(e){fail(errorText(e,"进度保存失败，请重试。"));return false}
    finally{wait(false)}
  }
  const study={marks:texts?.exam.marks||[],toggle,pending};
  return <main className="y4 learn" hidden={!active}>
    <div className="mt-wrap">
    {error&&<div className="learn-error" role="alert">{error}
      <button onClick={()=>{fail("");if(!texts)reload(n=>n+1)}}>{texts?"关闭":"重新加载"}</button></div>}
    {!texts?!error&&<p className="mt-load" role="status">正在载入学习资料…</p>:<>
      {(ready||invite)&&<NextSteps ready={ready} enrolled={!!learning?.enrolled}><Wheat/></NextSteps>}
      {desk&&<FieldGuide><Questions text={texts.faq} quick/></FieldGuide>}
      {reading&&!(page==="handbook"?manual:reference).length?<p role="alert">暂时无法载入章节，请联系管理员。</p>:reading&&<Book key={page} refBook={page==="journey"} questions={page==="handbook"&&view==="questions"}
        sections={page==="handbook"?manual:reference} study={study} text={page==="handbook"?texts.faq:texts.reference}/>}
      {page==="journey"&&!invite&&!reading&&!testing&&<Journey exam={texts.exam} study={{...study,pending:pending||busy}} refresh={refresh} sections={reference}/>}
      {learning?.quiz!==false&&<div className="learn-exam" hidden={!testing}>
        <aside><Link to="/journey" className="learn-back"><ArrowLeft size={16}/>成长之路</Link>
          <h1>L2 认证测验</h1><p>先阅读题目，再开始录音。请使用教学案例，避免透露真实学生信息。</p>
          {localReview&&<a className="learn-book-link" href={localReview}>本机审题 · 36 道简答题 <ArrowRight size={16}/></a>}
          <button disabled={busy} className="learn-download" onClick={()=>download(texts.oral,"本次口试")}><ArrowDownToLine size={16}/>下载本次试题</button>
        </aside>
        <article><OralPractice text={texts.oral} active={testing} exam={texts.exam} onBusy={setBusy}
          submittedCode={code=>set(d=>d&&({...d,exam:{...d.exam,states:{...d.exam.states,[code]:"pending"}}}))}/></article>
      </div>}
    </>}
    </div>
  </main>;
}
