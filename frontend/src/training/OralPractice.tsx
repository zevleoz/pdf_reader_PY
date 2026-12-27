import { useEffect, useRef, useState } from "react";
import { ChevronDown, Mic, Square } from "lucide-react";

import { errorText, submitAudio } from "@/lib/api";
import { toWave } from "./recording";

type Clip = {blob:Blob; url:string; ext:string; seconds:number};
type Props = {exam:{paper:number;codes:string[];states:Record<string,string>};text:string; active:boolean; onBusy:(busy:boolean)=>void; submittedCode:(code:string)=>void};
const time = (s:number) => [Math.floor(s/60),s%60].map(n=>String(n).padStart(2,"0")).join(":");
const release = (stream:MediaStream) => stream.getTracks().forEach(track=>track.stop());

export default function OralPractice({text,active,onBusy,exam,submittedCode}:Props) {
  const [intro,...questions]=text.trim().split(/^(?=第 \d+ 题　)/m);
  const [index,setIndex]=useState(()=>{
    const retake=exam.codes.findIndex(c=>exam.states[c]==="retake");
    return retake>=0?retake:Math.max(0,exam.codes.findIndex(c=>!exam.states[c]));
  });
  const [title,scenario,task]=questions[index].trim().split("\n\n");
  const [clips,setClips]=useState<Record<number,Clip>>({});
  const [status,setStatus]=useState<"idle"|"waiting"|"recording"|"saving">("idle");
  const [seconds,setSeconds]=useState(0);
  const [error,setError]=useState("");
  const recorder=useRef<MediaRecorder>();
  const request=useRef(0);
  const urls=useRef(new Set<string>());
  const [sending,setSending]=useState(false);
  const states=exam.states;
  const code=exam.codes[index];
  const state=states[code];
  const submitted=!!state&&state!=="retake";
  const busy=status!=="idle"||sending;
  const clip=clips[index];

  useEffect(()=>{
    if(!active) {
      request.current++;
      if(recorder.current?.state==="recording") recorder.current.stop();
      else if(!recorder.current) setStatus("idle");
    }
  },[active]);
  useEffect(()=>{
    onBusy(busy);
    if(!busy&&!Object.keys(clips).some(i=>!states[exam.codes[+i]]||states[exam.codes[+i]]==="retake"))return;
    function warn(e:BeforeUnloadEvent){e.preventDefault();e.returnValue=true}
    window.addEventListener("beforeunload",warn);
    return ()=>window.removeEventListener("beforeunload",warn);
  },[busy,clips,onBusy,states,exam.codes]);
  useEffect(()=>()=>{
    request.current++;
    const rec=recorder.current;
    if(rec) {
      rec.onstop=null;
      if(rec.state!=="inactive")rec.stop();
      release(rec.stream);
    }
    for(const url of urls.current)URL.revokeObjectURL(url);
  },[]);

  async function record(){
    setError("");
    if(!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder){
      setError("浏览器不支持录音。请在安全连接下打开，或用设备录音工具逐题录制。");
      return;
    }
    const id=++request.current;
    setStatus("waiting");
    let stream:MediaStream|undefined;
    try {
      stream=await navigator.mediaDevices.getUserMedia({audio:true});
      if(request.current!==id){release(stream);return}
      const rec=new MediaRecorder(stream);
      const chunks:Blob[]=[];
      const start=performance.now();
      const elapsed=()=>Math.floor((performance.now()-start)/1000);
      rec.ondataavailable=e=>{if(e.data.size)chunks.push(e.data)};
      let failed=false;
      rec.onerror=()=>{failed=true};
      rec.onstop=()=>{
        recorder.current=undefined;
        release(rec.stream);
        setStatus("idle");
        if(failed||!chunks.length){
          setError("未取得完整录音，请检查麦克风后重试。");
          return;
        }
        const type=rec.mimeType || chunks[0].type;
        const blob=new Blob(chunks,{type});
        const url=URL.createObjectURL(blob);
        urls.current.add(url);
        const ext=type.includes("mp4")?"m4a":type.includes("ogg")?"ogg":"webm";
        const saved={url,blob,ext,seconds:elapsed()};
        setClips(old=>({...old,[index]:saved}));
      };
      rec.start(1000);
      recorder.current=rec;
      setSeconds(0);
      setStatus("recording");
      const timer=window.setInterval(()=>setSeconds(elapsed()),250);
      rec.addEventListener("stop",()=>clearInterval(timer),{once:true});
    }catch{
      if(stream) release(stream);
      if(request.current!==id)return;
      setStatus("idle");
      setError("无法使用麦克风。请检查浏览器权限后重试，或使用设备上的录音工具。");
    }
  }
  async function submit(){
    if(!clip||busy||submitted||!window.confirm("确认提交本题录音供带教回听、转写和 AI 评分？提交后仅管理员退回时可重录。")) return;
    setSending(true);
    setError("");
    try {
      const wav=await toWave(clip.blob);
      await submitAudio("/api/institute/oral/submit/"+exam.paper+"/"+code,wav);
      submittedCode(code);
    } catch(e) {
      setError(errorText(e,"提交失败，请下载保存录音后重试。"));
    } finally { setSending(false) }
  }

  function remove(){
    if(!window.confirm("删除本题在此页面的录音？已下载的文件会保留。"))return;
    URL.revokeObjectURL(clip.url);
    urls.current.delete(clip.url);
    const next={...clips};
    delete next[index];
    setClips(next);
  }

  return <>
    <p className="y4-caption">每题至少 3 分钟 · 共 {questions.length} 题 · 已提交 {Object.values(states).filter(s=>s!=='retake').length} 题</p>
    <details className="y4-start"><summary>口试要求<ChevronDown size={18}/></summary>
      <p className="y4-instructions">{intro.split("\n").slice(1).join("\n").trim()}</p>
    </details>
    <div className="y4-numbers">{questions.map((_,i)=>
      <button key={i} disabled={busy} aria-label={"第 "+(i+1)+" 题"+(clips[i]?"，有录音":"")}
        data-state={states[exam.codes[i]]} aria-pressed={index===i} onClick={()=>{setIndex(i);setError("")}}>
        {i+1}{(clips[i]||states[exam.codes[i]])&&<i/>}
      </button>)}</div>
    <div className="learn-question-nav">
      <button disabled={busy||index===0} onClick={()=>{setIndex(index-1);setError("")}}>← 上一题</button>
      <span>{index+1} / {questions.length}</span>
      <button disabled={busy||index===questions.length-1} onClick={()=>{setIndex(index+1);setError("")}}>下一题 →</button>
    </div>
    <div className="y4-scenario">
      <h3>{title} {state==="retake"?"· 请重录":submitted?"· 已提交":""}</h3>
      <p>{scenario}</p><p>{task}</p>
      <p className="exam-guide">先讲初步判断及两条依据，再比较另一种解释。加入补充材料后，哪些判断要改？最后说明还需要什么证据、不同结果会怎样改变结论。</p>
    </div>
    <div className="y4-recorder">
      {submitted ? <p role="status">本题录音已提交，{state==="final"?"带教已完成复核。":"请等待带教复核。"}可以继续其他题目。</p> :
      <div className="y4-controls">
        <strong>{time(clip?.seconds??(busy?seconds:0))} <small>/ 03:00</small></strong>
        {status==="waiting" ? <button onClick={()=>{request.current++;setStatus("idle")}}>取消授权请求</button> :
         status==="recording" ? <button className="y4-primary" onClick={()=>{
           setStatus("saving");if(recorder.current?.state==="recording")recorder.current.stop();
         }}><Square size={14} fill="currentColor"/>停止录音</button> :
         status==="saving" ? <span>正在处理…</span> :
         clip ? <><button disabled={sending} onClick={remove}>删除本题录音</button>
           <a className="y4-primary" href={clip.url} download={"Y4-Q"+(index+1)+"-"+clip.seconds+"s."+clip.ext}>下载录音</a></> :
         <button className="y4-primary" onClick={record}><Mic size={16}/>开始录音</button>}
      </div>}
      {status==="recording" && <progress max={180} value={seconds} aria-label="录音时长"/>}
      {error && <p role="alert">{error}</p>}
      {clip && <><audio src={clip.url} controls preload="metadata" ref={el=>{if(!active)el?.pause()}}/>
        {!submitted && <p role="status">{clip.seconds<180?"录制不足 3 分钟，请重录本题。":"录音计时已满 3 分钟，请回听核实有效作答时长。"}</p>}
        {!submitted && <div className="y4-controls"><button className="y4-primary" disabled={sending||clip.seconds<180} onClick={submit}>{sending?"正在提交…":"提交本题"}</button></div>}</>}
      <p>提交后由管理员回听、转写和复核 AI 初评。请勿透露真实学生信息。未提交的录音只保存在本页，离开测验会停止录音，刷新前请提交或下载。</p>
    </div>
  </>;
}
