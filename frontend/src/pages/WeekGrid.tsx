import { Fragment, useEffect, useRef, useState } from "react";
import { ChevronDown } from "lucide-react";
import { md, parseDay, slotKey, timeRange, wdOf } from "./booking/model";
import type { CalendarData } from "./Calendar";

type Cell = {row:number; col:number};
type Gesture = {id:number; start:Cell; open:boolean};
type Props = {
  dates:string[]; slots:string[]; selected:Set<string>; closed:Set<string>;
  blocked:Map<string,CalendarData["meetings"][number]>;
  touchDrag:boolean; live:boolean; saving:boolean;
  onSelect:(next:Set<string>)=>void; openDay:(day:number)=>void;
  onDrag:(active:boolean)=>void;
};

function cellAt(el:Element|null):Cell|undefined {
  const button=el?.closest<HTMLElement>("[data-row][data-col]");
  if(button) return {row:Number(button.dataset.row),col:Number(button.dataset.col)};
}

export default function WeekGrid({dates,slots,selected,blocked,closed,touchDrag,live,saving,onSelect,openDay,onDrag}:Props) {
  const [cursor,point]=useState<Cell>();
  const gesture=useRef<Gesture>();
  const tap=useRef(false);
  const [tabCell,setTabCell]=useState({row:0,col:0});
  const grid=useRef<HTMLDivElement>(null);
  const drag=gesture.current;
  const keyAt=({row,col}:Cell)=>slotKey(dates[col],slots[row]);
  const editable=(key:string)=>!blocked.has(key)&&!closed.has(key);
  const key=cursor&&keyAt(cursor);
  const active=key&&blocked.get(key);

  // Recompute from the untouched draft on every move, so dragging back shrinks the rectangle.
  function changes(from:Gesture, to:Cell) {
    const keys=new Set<string>();
    const {start,open}=from;
    for(let col=Math.min(start.col,to.col);col<=Math.max(start.col,to.col);col++){
      for(let row=Math.min(start.row,to.row);row<=Math.max(start.row,to.row);row++){
        const k=keyAt({col,row});
        if(editable(k)&&open!==selected.has(k))keys.add(k);
      }
    }
    return keys;
  }
  const area=drag&&cursor?changes(drag,cursor):new Set<string>();
  function commit(keys:Set<string>,open:boolean) {
    if(!keys.size||saving)return;
    const next=new Set(selected);
    keys.forEach(k=>open?next.add(k):next.delete(k));
    onSelect(next);
  }
  function cancel() {
    gesture.current=undefined;
    point(undefined);
    onDrag(false);
  }
  useEffect(()=>{
    if(!live){cancel();return}
    const escape=(e:KeyboardEvent)=>{if(e.key==="Escape")cancel()};
    window.addEventListener("blur",cancel);
    window.addEventListener("keydown",escape);
    return ()=>{
      window.removeEventListener("blur",cancel);
      window.removeEventListener("keydown",escape);
    };
  },[live,onDrag]);

  function start(e:React.PointerEvent<HTMLButtonElement>,cell:Cell) {
    if(gesture.current||!e.isPrimary||e.button!==0||saving)return;
    // In tap mode the browser owns vertical scroll and generates a click only for a real tap.
    tap.current=e.pointerType==="touch"&&!touchDrag;
    if(tap.current)return;
    const key=keyAt(cell);
    if(!editable(key))return;
    e.currentTarget.setPointerCapture(e.pointerId);
    gesture.current={id:e.pointerId,start:cell,open:!selected.has(key)};
    point(cell);
    onDrag(true);
  }
  function hit(e:React.PointerEvent) {
    const el=document.elementFromPoint(e.clientX,e.clientY);
    if(grid.current?.contains(el))return cellAt(el);
  }
  function move(e:React.PointerEvent) {
    if(gesture.current?.id!==e.pointerId)return;
    const cell=hit(e);
    if(cell&&(cell.row!==cursor?.row||cell.col!==cursor?.col))point(cell);
  }
  function release(e:React.PointerEvent) {
    const current=gesture.current;
    if(!current||current.id!==e.pointerId)return;
    const end=hit(e)??cursor??current.start;
    commit(changes(current,end),current.open);
    cancel();
  }
  function navigate(e:React.KeyboardEvent,cell:Cell) {
    const {row,col}=cell;
    const target:Record<string,Cell>={
      ArrowUp:{row:row-1,col},ArrowDown:{row:row+1,col},
      ArrowLeft:{row,col:col-1},ArrowRight:{row,col:col+1},
    };
    const to=target[e.key];
    if(!to)return;
    e.preventDefault();
    grid.current?.querySelector<HTMLButtonElement>('[data-row="'+to.row+'"][data-col="'+to.col+'"]')?.focus();
  }

  const hint=drag?(drag.open?"开放":"取消")+" "+area.size+" 个开始时间":
    cursor&&key?md(dates[cursor.col])+" · "+(active?timeRange(active.slot.slice(-5))+" 已预约":
      timeRange(slots[cursor.row])+(closed.has(key)?" 办公室休息":selected.has(key)?" 可约":" 未开放")):"";
  return <>
    <div ref={grid} className="mt-grid" role="group" aria-label="每周排班" data-touch={touchDrag} data-dragging={!!drag}
      style={{gridTemplateColumns:"var(--axis) repeat("+dates.length+",minmax(0,1fr))"}}
      onPointerMove={move} onPointerUp={release}
      onLostPointerCapture={e=>{if(gesture.current?.id===e.pointerId)cancel()}}
      onPointerCancel={cancel} onPointerLeave={()=>{if(!gesture.current)point(undefined)}}>
      <span className="mt-grid-corner">开始</span>
      {dates.map((date,col)=><button key={date} className="mt-column" data-highlight={cursor?.col===col}
        title="编辑当天或复制排班" aria-label={md(date)+" "+wdOf(date)+" 编辑当天排班"} onClick={()=>openDay(col)}>
        {wdOf(date)}<b>{parseDay(date).getDate()}</b><ChevronDown size={13}/>
      </button>)}
      {slots.map((time,row)=>{
        const split=row>0&&slots[row-1]<"12:00"&&time>="12:00";
        return <Fragment key={time}>
          {split&&<span className="mt-noon" aria-hidden="true"/>}
          <span className="mt-hour" data-half={time.endsWith("30")} data-highlight={cursor?.row===row}>{time}</span>
          {dates.map((date,col)=>{
            const k=slotKey(date,time), cell={row,col};
            const meeting=blocked.get(k), booked=meeting?.slot===k;
            const state=meeting?(booked?"booked":meeting.slot<k?"occupied":"buffer"):
              closed.has(k)?"closed":(area.has(k)?drag?.open:selected.has(k))?"open":"off";
            const prev=slotKey(date,slots[row-1]);
            const label=state==="open"&&(split||!row||!editable(prev)||!(area.has(prev)?drag?.open:selected.has(prev)));
            const description=meeting?(booked?"":time+" 不可选，")+timeRange(meeting.slot.slice(-5))+" 已预约":
              timeRange(time)+(closed.has(k)?" 办公室休息":state==="open"?" 可约":" 未开放");
            return <button key={k} type="button" className="mt-cell" data-row={row} data-col={col}
              data-state={state} data-preview={area.has(k)} data-start={time} data-range={timeRange(time)} aria-label={md(date)+" "+wdOf(date)+" "+description}
              aria-disabled={!editable(k)} aria-pressed={editable(k)?state==="open":undefined}
              onPointerDown={e=>start(e,cell)}
              onPointerEnter={e=>{if(!gesture.current&&e.pointerType==="mouse")point(cell)}}
              tabIndex={tabCell.col===col&&tabCell.row===row?0:-1}
              onFocus={()=>{setTabCell(cell);if(!gesture.current)point(cell)}} onBlur={()=>{if(!gesture.current)point(undefined)}}
              onKeyDown={e=>navigate(e,cell)}
              onClick={e=>{
                if(!editable(k))return;
                if(e.detail===0||tap.current)commit(new Set([k]),!selected.has(k));
                tap.current=false;
              }}>
              {booked?<><span>{timeRange(time)}</span><b>已约</b></>:label?time:null}
            </button>;
          })}
        </Fragment>;
      })}
    </div>
    <div className="mt-grid-info">
      {hint||<><span className="mt-mouse-tip">跨天拖选或取消，点击日期可复制排班</span><span className="mt-touch-tip">{touchDrag?"拖选或取消，完成后关闭拖选":"点选时段，点日期编辑全天"}</span></>}
      <span>每场 2 小时 · 北京时间</span>
    </div>
  </>;
}
