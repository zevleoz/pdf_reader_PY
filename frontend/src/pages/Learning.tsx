import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, ChevronDown, House, LockKeyhole } from "lucide-react";
import { errorText, postJSON } from "@/lib/api";
import type { Learning } from "@/lib/boot";
import "./learning.css";

const api = "/api/institute/learning";
const destinations = {
  handbook: [ "我已读完并理解 L1 手册和问答", "/app/handbook?view=ready" ],
  enroll: [ "我想报名成为 L2", "/app/journey" ],
  quiz: [ "已读完教材，进入测验", "/app/journey?view=quiz" ],
};

export function Unlock({action}:{action:keyof typeof destinations}) {
  const [busy, wait] = useState(false);
  const [error, fail] = useState("");
  const [label, path] = destinations[action];
  async function proceed() {
    wait(true);
    fail("");
    try {
      await postJSON(api, {action});
      // Fetch fresh boot permissions and only the newly available materials.
      window.location.replace(path);
    } catch (e) {
      fail(errorText(e));
      wait(false);
    }
  }
  return <div className="fi-action">
    <button disabled={busy} className="learn-primary" onClick={proceed}>
      {busy ? "正在保存…" : label}<ArrowRight size={18}/>
    </button>
    {error && <p role="alert">{error}</p>}
  </div>;
}

export function HomeChoice({learning}:{learning:Learning}) {
  const [home, setHome] = useState(learning.home);
  const [status, notify] = useState("");
  const [busy, wait] = useState(false);
  useEffect(() => {
    if (!status) return;
    const timer = window.setTimeout(() => notify(""), 3500);
    return () => window.clearTimeout(timer);
  }, [status]);
  async function save(value:Learning["home"]) {
    notify("");
    wait(true);
    try {
      await postJSON(api, {home:value});
      setHome(value);
      notify("已保存");
    } catch (e) {
      notify(errorText(e));
    } finally {
      wait(false);
    }
  }
  return <div className="fi-home">
    <span role="status">{status}</span>
    <label title="设置登录首页"><House size={16}/><span><span>登录</span>首页</span><ChevronDown size={13}/>
      <select aria-label="登录首页" disabled={busy} value={home} onChange={e=>save(e.target.value as Learning["home"])}>
        <option value="handbook">L1 手册与速查</option>
        <option value="calendar">My availability</option>
        {learning.enrolled && <option value="journey">L2 成长之路</option>}
      </select>
    </label>
  </div>;
}

export function NextSteps({ready, enrolled, children}:{ready:boolean;enrolled:boolean;children:ReactNode}) {
  return <>
    <div className="learn-hero">
      <div>
        <h1>{ready ? "L1 手册已确认" : "L2 成长之路"}</h1>
        <p>{ready ? "现在可以安排工作时间，也可以随时开始 L2 学习。" : "报名后先读教材，再参加测验。完成测验后仍需由 L3 确认晋升。"}</p>
      </div>
      {children}
    </div>
    <div className="fi-next">
      {ready && <section>
        <h2>设置我的排班</h2><p>选择办公室和可预约时段，确认后发布。</p>
        <Link className="learn-primary" to="/calendar">My availability<ArrowRight size={18}/></Link>
      </section>}
      <section>
        {ready && <><h2>L2 成长之路</h2><p>自愿报名，读完解读教材后开放测验。</p></>}
        {enrolled ? <Link className="learn-primary" to="/journey">继续 L2 学习<ArrowRight size={18}/></Link> : <Unlock action="enroll"/>}
      </section>
    </div>
    {ready && <Link className="learn-book-link" to="/handbook">打开 L1 现场速查与手册<ArrowRight size={16}/></Link>}
    {!ready && <div className="learn-list">
      <div className="learn-step"><em>01</em><div><h3>L2 测评解读须知</h3><p>逐节保存阅读进度</p></div><span>报名后开放</span><LockKeyhole size={16}/></div>
      <div className="learn-step"><em>02</em><div><h3>L2 认证测验</h3><p>逐题录音，提交给带教复核</p></div><span>读完后开放</span><LockKeyhole size={16}/></div>
      <div className="learn-step"><em>03</em><h3>后续课程</h3><span>待更新</span></div>
    </div>}
  </>;
}

export function ReadingIntro({reference, section, questionsLeft, children}:{reference:boolean;section:number;questionsLeft:number;children:ReactNode}) {
  const inQA=section<0&&questionsLeft>0;
  return <div className="learn-hero fi-intro">
    <div>
      <h2>{inQA ? "继续阅读现场问答" : section < 0 ? "全部章节已读完" : reference ? "开始 L2 学习" : "从 L1 手册开始"}</h2>
      <p>{reference ? "读完全部章节后，即可参加 L2 认证测验。" : inQA ? "还有 "+questionsLeft+" 条问答未读，进度已保存。" : "读完手册和全部家长、学生问答，确认后即可设置排班或报名 L2。"}</p>
      {inQA ? <Link className="learn-primary" to="/handbook?view=questions">继续阅读<ArrowRight size={18}/></Link> :
        section < 0 ? <Unlock action={reference ? "quiz" : "handbook"}/> :
        <Link className="learn-primary" to={(reference ? "/journey?view=book&" : "/handbook?")+"chapter="+section}>
          {section === 0 ? "开始阅读" : "继续阅读第 "+(section+1)+" 节"}<ArrowRight size={18}/>
        </Link>}
    </div>
    {children}
  </div>;
}
