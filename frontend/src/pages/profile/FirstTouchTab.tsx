import { Link } from "react-router-dom";

import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";

import { Chip, dtShort, EmptyPanel, fmtFTTime, Tag, type ChipTone, useProfile } from "./common";

const PHASE_LABELS = ["会前准备", "兴趣记录", "会后整理"];

export default function FirstTouchTab() {
  const { data } = useProfile();
  const ft = data.first_touch;
  const canWrite = data.permissions.can_write;
  const status = ft.status || "not_started";
  const reports = ft.reports || [];

  let label = "未开始";
  let tone: ChipTone = "sn";
  if (status === "completed") {
    label = "已完成" + (reports.length ? " · v" + reports[0].version : "");
    tone = "s0";
  } else if (status === "in_progress") {
    const phase = ft.step == null ? null : PHASE_LABELS[ft.step];
    label = phase ? "进行中 · " + phase : "进行中";
    tone = "sn";
  } else if (status === "needs_y4") {
    label = "需先完成 Y4";
    tone = "s2";
  }

  const phase = ft.step == null ? null : PHASE_LABELS[ft.step];
  const lastSaved = ft.updatedAt ? fmtFTTime(ft.updatedAt) : "";
  const progress = [phase ? "当前阶段 · " + phase : "", lastSaved ? "最近保存 " + lastSaved : ""]
    .filter(Boolean)
    .join(" · ");

  let sub = "已完成 Y4，可以直接开始首次会谈。";
  if (ft.restricted) sub = "当前账号不能查看 First Touch 内容";
  else if (status === "needs_y4") sub = "该学生还没有完整的 Y4 报告，不能开始会谈。";
  else if (progress) sub = progress;

  let action = null;
  if (!ft.restricted) {
    if (!ft.canStart) {
      if (canWrite) {
        action = (
          <Button variant="outline" asChild>
            <Link to={"?tab=y4"}>打开 Y4 画像</Link>
          </Button>
        );
      }
    } else {
      let text = "继续会谈";
      if (!canWrite || status === "completed" || !ft.sessionId) {
        text = canWrite && !ft.sessionId ? "开始 First Touch" : "查看 First Touch";
      }
      action = (
        <Button asChild>
          <Link to={"/first-touch/students/" + data.student.id}>{text}</Link>
        </Button>
      );
    }
  }

  return (
    <div>
      <EmptyPanel
        title={
          <>
            First Touch <Chip tone={tone} className="ml-1 align-middle">{label}</Chip>
          </>
        }
        line={sub}
      >
        {action ? <div className="flex flex-wrap justify-center gap-2">{action}</div> : null}
      </EmptyPanel>
      {ft.restricted ? (
        <p className="py-3 text-center font-mono text-sm">
          {ft.updatedAt ? "更新 " + dtShort(ft.updatedAt) : ""}
          {ft.confirmedAt ? " · 报告确认 " + dtShort(ft.confirmedAt) : ""}
        </p>
      ) : (
        <div className="grid gap-5 pb-3">
          {ft.interests && ft.interests.length > 0 ? (
            <div>
              <p className="mb-1.5 text-sm text-mute">兴趣（喜欢 + 擅长 最高的 6 项）</p>
              <div className="flex flex-wrap gap-1.5">
                {ft.interests.map((i) => (
                  <Tag key={i.label} tone="soft">
                    {i.specialFocus ? "★ " : ""}
                    {i.label}
                    {" · " + i.preferenceScore + "/" + i.competenceScore}
                  </Tag>
                ))}
              </div>
              <p className="mt-2 text-sm text-mute">
                {(ft.scoredCount || 0) + " 项已评分 · " + (ft.pendingCount || 0) + " 项待评"}
              </p>
            </div>
          ) : null}
          {reports.length > 0 ? (
            <div>
              <p className="mb-1.5 text-sm text-mute">已确认报告</p>
              <Table className="min-w-[480px]">
                <TableHeader>
                  <TableRow>
                    <TableHead>版本</TableHead>
                    <TableHead>确认时间</TableHead>
                    <TableHead>确认人</TableHead>
                    <TableHead />
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {reports.map((r) => (
                    <TableRow key={r.id}>
                      <TableCell className="font-mono">{"v" + r.version}</TableCell>
                      <TableCell className="font-mono">{fmtFTTime(r.confirmedAt)}</TableCell>
                      <TableCell>{r.confirmedBy || "—"}</TableCell>
                      <TableCell className="whitespace-nowrap text-right">
                        <span className="inline-flex gap-2">
                          <Button variant="outline" size="sm" asChild>
                            <a href={"/api/growth-talk/reports/" + r.id + "/download.pdf"} target="_blank" rel="noreferrer">
                              PDF
                            </a>
                          </Button>
                          <Button variant="outline" size="sm" asChild>
                            <a href={"/api/growth-talk/reports/" + r.id + "/download.json"} download>
                              JSON
                            </a>
                          </Button>
                        </span>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          ) : (
            <p className="text-sm text-mute">还没有已确认报告。在会谈第 ③ 步确认后，版本会按时间列在这里。</p>
          )}
        </div>
      )}
    </div>
  );
}
