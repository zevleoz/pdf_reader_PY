import * as React from "react";
import { Link } from "react-router-dom";
import { CalendarDays, Upload } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { getJSON } from "@/lib/api";
import { useBoot, type NavLink } from "@/lib/boot";
import { cn } from "@/lib/utils";
import PageHeader from "@/shell/PageHeader";
import { useGoLink } from "@/shell/useGoLink";

import AssessorPanel from "./booking/AssessorPanel";
import { PackageDialog, type Pkg } from "./workbench/Dialogs";
import { weekday, type Notify, type QueueItem, type WorkbenchData, type WorkbenchMode } from "./workbench/model";
import QueueList, { AssignList, itemKey } from "./workbench/QueueList";
import { SideTitle, UpcomingList } from "./workbench/Side";

function findLink(groups: { links: NavLink[] }[], key: string): NavLink | null {
  for (const g of groups) {
    const hit = g.links.find((l) => l.key === key);
    if (hit) return hit;
  }
  return null;
}

type LoadState = { status: "loading" } | { status: "error" } | { status: "ready"; data: WorkbenchData };

export default function Workbench() {
  const boot = useBoot();
  const go = useGoLink();
  const bookingsLink = React.useMemo(() => findLink(boot.nav, "tools.bookings"), [boot.nav]);
  const [state, setState] = React.useState<LoadState>({ status: "loading" });
  const [mode, setMode] = React.useState<WorkbenchMode | null>(null);
  const skipModeFetch = React.useRef(false);
  const [reload, setReload] = React.useState(0);
  const [removed, setRemoved] = React.useState<string[]>([]);
  const [pkg, setPkg] = React.useState<Pkg | null>(null);
  const [showAvailability, setShowAvailability] = React.useState(false);
  const availabilityTrigger = React.useRef<HTMLButtonElement>(null);
  const [notice, setNotice] = React.useState<{ text: string; kind: "ok" | "error" } | null>(null);
  const noticeTimer = React.useRef<number | undefined>(undefined);
  const notify: Notify = React.useCallback((text, kind = "ok") => {
    setNotice({ text, kind });
    window.clearTimeout(noticeTimer.current);
    noticeTimer.current = window.setTimeout(() => setNotice(null), 4000);
  }, []);
  React.useEffect(() => () => window.clearTimeout(noticeTimer.current), []);

  React.useEffect(() => {
    if (skipModeFetch.current) {
      skipModeFetch.current = false;
      return;
    }
    let cancelled = false;
    setState({ status: "loading" });
    setRemoved([]);
    getJSON<WorkbenchData>("/api/profiling/workbench" + (mode ? "?mode=" + mode : ""))
      .then((data) => {
        if (cancelled) return;
        setState({ status: "ready", data });
        if (mode === null) {
          skipModeFetch.current = true;
          setMode(data.mode);
        }
      })
      .catch(() => {
        if (!cancelled) setState({ status: "error" });
      });
    return () => {
      cancelled = true;
    };
  }, [reload, mode]);

  const today = new Date();
  const todayText = today.getMonth() + 1 + " 月 " + today.getDate() + " 日 " + weekday(today);
  const data = state.status === "ready" ? state.data : null;
  const queue: QueueItem[] = data ? data.queue.filter((i) => !removed.includes(itemKey(i))) : [];
  const pending = data?.pending_assignments ?? [];
  const total = queue.length + pending.length;
  const canWrite = !!data?.permissions.can_write;
  const scopeLabel = data ? (data.mode === "all" ? "全部事项" : ["我的学生", data.bound_advisor].filter(Boolean).join(" · ")) : "";

  const modeSwitch = data?.can_switch ? (
      <div role="group" aria-label="工作台范围" className="inline-flex border border-rule">
        {([["mine", "我的学生"], ["all", "全部事项"]] as [WorkbenchMode, string][]).map(([key, label]) => (
          <button
            key={key}
            type="button"
            aria-pressed={data.mode === key}
            className={cn(
              "min-h-8 px-3 text-[12.5px] font-semibold first:border-r first:border-rule",
              data.mode === key ? "bg-ink text-white" : "text-mute hover:text-ink",
            )}
            onClick={() => {
              if (data.mode !== key) setMode(key);
            }}
          >
            {label}
          </button>
        ))}
      </div>
  ) : null;

  const actions = (
    <div className="flex flex-wrap gap-2">
      {bookingsLink ? (
        <Button variant="outline" className="rounded-none border-rule shadow-none" onClick={() => go(bookingsLink)}>
          <CalendarDays />
          找预约时段
        </Button>
      ) : null}
      {canWrite ? (
        <>
          <Button variant="outline" className="rounded-none shadow-none" asChild>
            <Link to="/questionnaires?create=1">新建问卷任务</Link>
          </Button>
          <Button className="rounded-none shadow-none" asChild>
            <Link to="/students?action=upload">
              <Upload />
              上传测评报告
            </Link>
          </Button>
        </>
      ) : null}

    </div>
  );

  return (
    <div>
      <PageHeader
        title="工作台"
        sub={data ? scopeLabel + " · " + total + " 件事等你处理 · " + todayText : todayText}
        actions={data ? actions : undefined}
      />

      {state.status === "error" ? (
        <div className="py-10">
          <p className="mb-3">无法载入</p>
          <Button variant="outline" onClick={() => setReload((n) => n + 1)}>
            重试
          </Button>
        </div>
      ) : !data ? (
        <div aria-busy="true" className="grid gap-3">
          <Skeleton className="h-16 w-full" />
          <Skeleton className="h-40 w-full" />
        </div>
      ) : (
        <>
          {modeSwitch && <div className="mb-4">{modeSwitch}</div>}
          <div className={cn(
            "grid grid-cols-1 items-start gap-x-8 gap-y-6",
            showAvailability
              ? "lg:grid-cols-[minmax(270px,0.82fr)_minmax(0,1.48fr)]"
              : "md:grid-cols-[minmax(0,1.08fr)_minmax(0,1fr)]",
          )}>
            <section aria-label="待处理" className="min-w-0">
              {total === 0 ? (
                <div className="border-t-2 border-rule px-4 py-11 text-center text-mute">
                  <b className="mb-1 block text-base text-ink">
                    {data.mode === "mine" ? "我的学生暂无待办" : "当前范围没有待办"}
                  </b>
                  新的任务会出现在这里。
                </div>
              ) : (
                <>
                  <AssignList rows={pending} />
                  {queue.length > 0 ? (
                    <>
                      <SideTitle>待处理</SideTitle>
                      <QueueList
                        items={queue}
                        canWrite={canWrite}
                        full={data.permissions.full}
                        bookingsLink={bookingsLink}
                        onRemove={(item) => setRemoved((r) => [...r, itemKey(item)])}
                        onPackage={setPkg}
                        notify={notify}
                      />
                    </>
                  ) : null}
                </>
              )}
              <div className="mt-4 flex flex-wrap justify-end gap-4">
                <a href="/workspace" className="text-[12.5px] text-mute hover:underline">旧版工作台</a>
                <Link to="/questionnaires" className="text-[12.5px] font-semibold text-hl hover:underline">
                  全部问卷任务
                </Link>
              </div>
            </section>

            <aside id="workbench-schedule" aria-label="预约与排班"
              className={cn("min-w-0", showAvailability && "order-first lg:order-none")}>
              {showAvailability && boot.user.is_assessor ? (
                <section aria-label="我的可约时段" className="border-t-2 border-rule pt-[9px]">
                  <AssessorPanel onClose={() => {
                    setShowAvailability(false);
                    requestAnimationFrame(() => availabilityTrigger.current?.focus({ preventScroll: true }));
                  }} />
                </section>
              ) : (
                <UpcomingList rows={data.upcoming} bookingsLink={bookingsLink}
                  actions={boot.user.role==="admin" ? (
                    <Link to="/calendar" className="border-r border-line pr-3 text-[12.5px] font-semibold text-ink hover:underline">My availability</Link>
                  ) : boot.user.is_assessor ? (
                    <button type="button" ref={availabilityTrigger}
                      aria-controls="workbench-schedule" onClick={() => setShowAvailability(true)}
                      className="border-r border-line pr-3 text-[12.5px] font-semibold text-ink hover:underline">
                      我的可约时段
                    </button>
                  ) : null} />
              )}
            </aside>
          </div>

        </>
      )}

      {pkg ? <PackageDialog pkg={pkg} onClose={() => setPkg(null)} notify={notify} /> : null}
      {notice ? (
        <div
          role="status"
          className={cn(
            "fixed bottom-4 left-4 right-4 z-[60] border bg-background px-4 py-3 text-sm sm:left-auto sm:max-w-sm",
            notice.kind === "error" ? "border-attention text-attention" : "border-rule",
          )}
        >
          {notice.text}
        </div>
      ) : null}
    </div>
  );
}
