import { Fragment, useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, BookOpen, ChevronLeft, ChevronRight, Eye, EyeOff, Search, Tablet } from "lucide-react";
import { errorText, postJSON } from "@/lib/api";
import "./field-guide.css";

const stages = ["A1/A2", "B4", "B6"];

// A four-tone LCD panorama. Move the sprout with the reader, independently of study progress.
function Field({step}:{step:number}) {
  return <svg className="field-scene" viewBox="0 0 200 40" aria-hidden="true" shapeRendering="crispEdges">
    <defs>
      <path id="fg-cloud" d="M0 6V4h4V2h4V0h7v2h3v2h5v2z"/>
      <path id="fg-grain" d="M0 0h1v-4H0v-2h1v1h1v-3h1v3h1v-1h1v2H4v1H3v3h1v-2h2v2H5v1H3v4H2V1H0z"/>
    </defs>
    <g fill="#e4efad"><use href="#fg-cloud" x="5" y="8"/><use href="#fg-cloud" x="110" y="4"/>
      <path d="M58 3h6v1h2v2h2v2h1v6h-1v2h-2v2h-2v1h-6v-1h-2v-2h-2v-2h-1V8h1V6h2V4h2z"/>
    </g>
    <path fill="#97ae67" d="M0 22h9v-2h7v-2h8v-3h12v2h8v3h8v2h22v-3h9v-3h6v-2h10v2h7v3h5v2h19v-3h9v-2h6v-2h9v2h7v3h9v3h16v-2h7v-2h7v22H0Z"/>
    <path fill="#627c47" d="M0 19h12v2h10v2h9v2h14v2h19v2h25v-2h20v-2h18v-2h18v-2h29v2h12v2h14v15H0Z"/>
    <path fill="#c4d789" d="M0 24h9v2h13v2h14v2h22v2H0zm200 3h-16v-1h-19v1h-12v2h-23v2h70z"/>
    <g fill="currentColor">
      <path d="M151 23V13h1v-2h2V9h2V7h3v2h2v2h2v2h1v10h-5v-5h-3v5z"/>
      <path fill="#c4d789" d="M153 14h2v2h-2zm7 0h2v2h-2z"/>
      <path stroke="currentColor" d="m149 2 17 16m-17 0 17-16"/>
      <path d="M148 2h3v2h2v2h2v2h-3V6h-2V4h-2zm18-1v3h-2v2h-2v2h-2V5h2V3h2V1zm0 17h-3v-2h-2v-2h-2v-2h3v2h2v2h2zm-18 0v-3h2v-2h2v-2h2v3h-2v2h-2v2z"/>
      <path d="M84 7h3v1h1V7h3v1h-2v1h-3V8h-2zm9-4h2v1h1V3h2v1h-1v1h-3V4h-1z"/>
      {[0,7,14,51,58,65,74,122,129,136,180,187,194].map(x=><use key={x} href="#fg-grain" x={x} y={30}/>)}
      <path d="M0 34h200v2H0zm0 4h200v2H0z"/>
      <g className="field-sprout" style={{transform:"translateX("+[33,96,162][step]+"px)"}}>
        <path d="M2 13h5v2h2v2h1v-3h2v-2h5v4h-2v2h-4v2h4v2h2v3h2v4h-2v2h-2v3h-4v-2H7v2H3v-3H1v-2h-2v-4h2v-3h2v-2h5v-2H4v-2H2z"/>
        <path fill="#e4efad" d="M5 22h8v1h2v6h-2v1H5v-1H3v-6h2z"/>
        <path d="M7 24h1v3H7zm5 0h1v3h-1z"/>
      </g>
    </g>
  </svg>;
}

function Console() {
  const [step, select] = useState(0);
  return <section className="field-case" aria-label="测评顺序速查">
    <div className="field-bezel">
      <div className="field-lcd">
        <div className="field-status"><h2>测评顺序</h2><span>约 2 小时</span><i aria-hidden="true"/></div>
        <div className="field-stages">
          {stages.map((code,i)=><Fragment key={code}>
            {i>0&&<ArrowRight aria-hidden="true" strokeWidth={3}/>}
            <button aria-pressed={step===i} onClick={()=>select(i)}>{code}</button>
          </Fragment>)}
        </div>
        <Field step={step}/>
      </div>
      <div className="field-brand" aria-hidden="true">Y4 &nbsp; FIELD GUIDE</div>
    </div>
    <div className="field-keys">
      <div className="field-arrows">
        <button aria-label="上一项" disabled={step===0} onClick={()=>select(step-1)}><ChevronLeft/></button>
        <button aria-label="下一项" disabled={step===stages.length-1} onClick={()=>select(step+1)}><ChevronRight/></button>
      </div>
      <div className="field-speaker" aria-hidden="true"/>
      <Link to="/handbook?chapter=1"><b aria-hidden="true">B</b>测前沟通</Link>
      <Link to="/handbook?chapter=3"><b aria-hidden="true">A</b>异常处理</Link>
    </div>
  </section>;
}

function TabletPin() {
  const [open, show] = useState(false);
  const [pin, setPin] = useState("");
  const [error, fail] = useState("");
  useEffect(()=>{
    if (!open) return;
    let active=true;
    const hide=()=>{active=false;setPin("");show(false)};
    const onKey=(e:KeyboardEvent)=>{if(e.key==="Escape")hide()};
    const timer=window.setTimeout(hide,15000);
    window.addEventListener("blur",hide);
    window.addEventListener("pagehide",hide);
    document.addEventListener("visibilitychange",hide);
    document.addEventListener("keydown",onKey);
    postJSON<{pin:string}>("/api/institute/training/y4/tablet-pin").then(data=>{
      if(active)setPin(data.pin);
    }).catch(err=>{if(active){hide();fail(errorText(err,"暂时无法查看，请重试。"))}});
    return ()=>{
      active=false;
      clearTimeout(timer);
      window.removeEventListener("blur",hide);
      window.removeEventListener("pagehide",hide);
      document.removeEventListener("visibilitychange",hide);
      document.removeEventListener("keydown",onKey);
    };
  },[open]);
  return <>
    <div className="field-pin">
      <Tablet size={19}/><span>平板管理中心登录密码</span>
      <strong>{open?pin||"…":"••••••"}</strong>
      <button aria-pressed={open} onClick={()=>{setPin("");fail("");show(!open)}}>
        {open?<><EyeOff size={17}/>隐藏</>:<><Eye size={17}/>显示</>}
      </button>
    </div>
    {error&&<p role="alert">{error}</p>}
  </>;
}

export default function FieldGuide({children}:{children:ReactNode}) {
  return <div className="field-guide">
    <div className="field-top">
      <h1>L1 现场速查</h1>
      <button className="field-jump" onClick={()=>{
        const input=document.querySelector<HTMLInputElement>(".field-faq input");
        input?.focus({preventScroll:true});
        input?.scrollIntoView({block:"center"});
      }}><Search size={16}/>问答</button>
      <Link to="/handbook?chapter=0"><BookOpen size={19}/>完整手册<ArrowRight size={17}/></Link>
    </div>
    <div className="field-columns">
      <div><Console/><TabletPin/></div>
      <section className="field-faq">{children}</section>
    </div>
  </div>;
}
