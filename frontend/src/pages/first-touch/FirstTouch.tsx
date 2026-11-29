import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useBoot } from '@/lib/boot';
import { bootstrap } from './bootstrap';
import { useWorkspace } from './useWorkspace';
import type { WorkspaceContext } from './controller';
import WorkspaceView from './WorkspaceView';
import './workspace.css';
function Session({ ctx }: { ctx: WorkspaceContext }) {
  const { controller, error, toast } = useWorkspace(ctx);
  if (error) return <p role="alert">{error}</p>;
  return (
    <>
      <nav className="mb-4 flex items-center justify-between gap-4 text-sm" aria-label="会谈导航">
        <Link className="hover:underline" to={'/students/' + encodeURIComponent(ctx.code) + '?tab=first_touch'}>
          学生档案 / {ctx.name} / First Touch
        </Link>
        <details className="relative">
          <summary className="cursor-pointer font-semibold">会谈工具</summary>
          <div className="absolute right-0 z-20 mt-1 grid w-40 gap-3 border bg-background p-3">
            <Link to={'/students/' + encodeURIComponent(ctx.code) + '?tab=y4'}>Y4 画像</Link>
            <a href="/first-touch">会谈列表</a>
            <a href={'/first-touch/guide?from=' + ctx.sid}>使用指南</a>
            {ctx.role === 'admin' && <a href={'/first-touch/archive/' + ctx.sid}>归档</a>}
            <a href={'/first-touch/students/' + ctx.sid}>原版会谈</a>
          </div>
        </details>
      </nav>
      {toast && <p role="status" className="my-3 border p-3">{toast}</p>}
      {controller ? <WorkspaceView c={controller} /> : <p>正在加载会谈…</p>}
    </>
  );
}
export default function FirstTouch() {
  const { sid = '' } = useParams();
  const boot = useBoot();
  const [state, setState] = useState<{ ctx?: WorkspaceContext; error?: string; restricted?: boolean }>({});
  useEffect(() => {
    const abort = new AbortController(); setState({});
    bootstrap(sid, boot, abort.signal).then(ctx => { if (!abort.signal.aborted) setState(ctx ? { ctx } : { restricted: true }); })
      .catch(error => { if (!abort.signal.aborted) setState({ error: error.message }); });
    return () => abort.abort();
  }, [sid, boot]);
  if (state.restricted) return <p>当前账号不能查看 First Touch 内容。</p>;
  if (state.error) return <p role="alert">{state.error}</p>;
  return state.ctx ? <Session key={sid} ctx={state.ctx} /> : <p>正在加载学生…</p>;
}
