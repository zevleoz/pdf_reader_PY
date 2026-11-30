import * as React from "react";

import { Button } from "@/components/ui/button";
import { errorText, getJSON, postJSON } from "@/lib/api";

import { useProfile, useResource } from "./common";

type SixAmPdfItem = {
  profile_id: number;
  version: number | null;
  report_date?: string | null;
  state: "missing" | "running" | "ready" | "stale" | "failed";
  error: string;
};

type PdfStatus = { items: SixAmPdfItem[] };
const STATUS_KEY = "sixpdf";

export function useSixAmPdfs() {
  const { code, cache } = useProfile();
  const url = "/students/" + encodeURIComponent(code) + "/api/six-am/pdf-status";
  const resource = useResource<PdfStatus>(STATUS_KEY, url);
  const running = resource.data?.items.some((item) => item.state === "running") ?? false;

  React.useEffect(() => {
    if (!running) return;
    let active = true;
    const timer = window.setTimeout(() => {
      getJSON<PdfStatus>(url)
        .then((result) => { if (active) cache.set(STATUS_KEY, result); })
        .catch(() => { if (active) cache.invalidate(STATUS_KEY); });
    }, 2000);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [cache, resource.data, running, url]);

  return resource;
}

export function sixAmPdfState(item: SixAmPdfItem): string {
  switch (item.state) {
    case "ready": return "PDF 可下载";
    case "running": return "生成中";
    case "stale": return "档案已更新，PDF 待重新生成";
    case "failed": return "生成失败";
    case "missing": return "PDF 待生成";
  }
}

export default function SixAmPdfActions({ item }: { item: SixAmPdfItem }) {
  const { code, data, cache, notify } = useProfile();
  const [busy, setBusy] = React.useState(false);
  const url = "/students/" + encodeURIComponent(code) + "/api/six-am/" + item.profile_id + "/pdf";
  const href = url + "/file";

  async function generate() {
    setBusy(true);
    try {
      const { item: result } = await postJSON<{ item: SixAmPdfItem }>(url);
      if (result.state === "ready") notify("6 AM 报告 已生成", "ok");
      if (result.state === "failed") notify(result.error || "6 AM 报告 生成失败，可重试", "error");
    } catch (error) {
      notify(errorText(error, "6 AM 报告 生成失败"), "error");
    } finally {
      cache.invalidate(STATUS_KEY);
      setBusy(false);
    }
  }

  if (item.state === "ready") {
    return (
      <>
        <Button variant="outline" size="sm" asChild>
          <a href={href} target="_blank" rel="noreferrer">预览 PDF</a>
        </Button>
        <Button variant="outline" size="sm" asChild>
          <a href={href + "?download=1"}>下载 PDF</a>
        </Button>
      </>
    );
  }

  if (busy || item.state === "running") {
    return <Button variant="outline" size="sm" disabled>生成中…</Button>;
  }

  if (!data.permissions.can_write) return null;

  return (
    <Button variant="outline" size="sm" onClick={() => void generate()}>
      {item.state === "failed" || item.state === "stale" ? "重新生成 PDF" : "生成 PDF"}
    </Button>
  );
}
