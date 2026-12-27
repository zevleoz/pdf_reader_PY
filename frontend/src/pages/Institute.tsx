import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowUpRight, CalendarDays, UserCheck, Users } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { getJSON, errorText } from "@/lib/api";
import { timeRange } from "./booking/model";
import PageHeader from "@/shell/PageHeader";

const views = { bookings: "全部预约", referrals: "顾问预约", reports: "生成报告" };
type View = keyof typeof views;
type Row = {
  name: string; code: string; stamp: string; kind?: string; number?: number; prep?: number;
  office?: string; requester_name?: string; advisor_name?: string; source?: string;
  assessor?: string; status: string;
};
type Activity = { counts: Record<View, number>; rows: Row[]; total: number; page_size: number };
const statuses: Record<string, string> = { pending: "待确认", confirmed: "已确认", completed: "已完成", cancelled: "已取消" };

export default function Institute() {
  const [view, setView] = useState<View>("bookings");
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [data, setData] = useState<Activity>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  useEffect(() => {
    let live = true;
    setLoading(true);
    setError("");
    const args = new URLSearchParams({ view, page: String(page), q: search.trim() });
    const handle = setTimeout(() => {
      getJSON<Activity>("/api/institute/activity?" + args)
        .then(result => { if (live) setData(result); })
        .catch(e => { if (live) setError(errorText(e)); })
        .finally(() => { if (live) setLoading(false); });
    }, search ? 220 : 0);
    return () => { live = false; clearTimeout(handle); };
  }, [view, page, search, refresh]);

  const reports = view === "reports";
  const pages = Math.ceil((data?.total ?? 0) / (data?.page_size ?? 25));
  return <section className="max-w-[1240px]">
    <PageHeader title="研究院总览" sub="麦田 Family Institute" actions={
      <div className="flex flex-wrap gap-2">
        <Button asChild variant="outline"><Link to="/institute/oral">L2 口试阅卷</Link></Button>
        <Button asChild variant="outline"><Link to="/calendar"><CalendarDays />My availability</Link></Button>
        <Button asChild variant="outline"><Link to="/users"><Users />账号管理</Link></Button>
        <Button asChild variant="outline"><Link to="/team?view=assign"><UserCheck />待分配</Link></Button>
        <Button asChild><Link to="/team"><CalendarDays />团队排班</Link></Button>
      </div>} />
    <nav aria-label="查看记录" className="grid grid-cols-3 border-b border-line pt-4">
      {(Object.keys(views) as View[]).map(k =>
        <button key={k} aria-pressed={view === k}
          className="border-b-2 border-transparent py-4 text-left text-sm text-mute transition-colors hover:text-ink aria-pressed:border-hl aria-pressed:text-ink"
          onClick={() => { setView(k); setSearch(""); setPage(1); }}>
          {views[k]}<b className="mt-1 block text-3xl tabular-nums tracking-tight md:text-4xl">{data?.counts[k] ?? "—"}</b>
        </button>)}
    </nav>
    <div className="my-5 flex flex-wrap items-center justify-between gap-3">
      <Input type="search" className="max-w-sm text-base sm:text-sm" value={search} maxLength={100}
        aria-label="搜索记录" placeholder={reports ? "搜索学生、编号或报告类型" : "搜索学生、编号、顾问或办公室"}
        onChange={e => { setSearch(e.target.value); setPage(1); }} />
      <small className="text-xs text-mute">{reports ? "按生成时间排序 · 含各版本" : "按预约提交时间排序"}　
        <button onClick={() => setRefresh(n => n + 1)} className="ml-2 text-ink underline underline-offset-4">刷新</button>
      </small>
    </div>
    {error ? <p className="text-attention" role="alert">{error}</p> : loading ?
      <p role="status" className="py-8 text-mute">载入中…</p> : !data?.rows.length ?
      <p className="border-t py-8 text-mute">{search ? "没有找到匹配的记录" : "暂无记录"}</p> :
      <div className="border-t-2 border-rule text-sm">
        {data.rows.map((row, i) => {
          const href = row.prep ? "/m1/preps/" + row.prep + "/report" : row.code ?
            "/app/students/" + encodeURIComponent(row.code) + "?tab=" + (reports ? "reports" : "schedule") : "";
          const detail = row.requester_name || row.advisor_name;
          const content = <>
            <div><b>{row.name}</b><small className="block text-mute">{row.code}</small></div>
            <div className="tabular-nums">{reports || !row.stamp ? row.stamp : row.stamp.slice(0, 11) + timeRange(row.stamp.slice(-5))}<small className="block text-mute">{reports ? "生成时间" : row.office}</small></div>
            <div>{reports ? row.kind + (row.kind === "Y4" ? " #" : " v") + row.number : row.source}
              {!reports && detail && <small className="block text-mute">{detail}</small>}</div>
            <div>{reports ? "查看报告" : statuses[row.status] ?? row.status}
              {!reports && <small className="block text-mute">{row.assessor || (row.status !== "cancelled" && "未分配")}</small>}</div>
            {href && <ArrowUpRight className="hidden md:block" size={16} />}
          </>;
          const style = "grid grid-cols-2 items-center gap-3 border-b py-3.5 md:grid-cols-[1fr_1fr_1fr_1fr_20px]";
          return href ? <a key={i} href={href} className={style + " transition-colors hover:bg-sunk"}>{content}</a> :
            <div className={style} key={i}>{content}</div>;
        })}
        <div className="mt-5 flex items-center gap-2 text-xs text-mute">
          <span className="mr-auto">共 {data.total} 条 · 第 {page} / {pages} 页</span>
          <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage(page - 1)}>上一页</Button>
          <Button size="sm" variant="outline" disabled={page >= pages} onClick={() => setPage(page + 1)}>下一页</Button>
        </div>
      </div>}
  </section>;
}
