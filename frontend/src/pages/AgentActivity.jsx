import { useState } from "react";
import { Bot, CheckCircle2, ChevronDown, ChevronUp, XCircle } from "lucide-react";
import { api } from "../services/api";
import { useAsync } from "../hooks/useAsync";
import { useApp } from "../context/AppContext";
import { Badge, Card, EmptyState, ErrorBanner, PageHeader, Spinner } from "../components/ui";
import { fmtDate, timeAgo } from "../services/format";

const STATUS_TONE = { completed: "green", ok: "green", degraded: "amber", failed: "red", error: "red" };

function Run({ run }) {
  const [open, setOpen] = useState(false);
  return (
    <li className="p-4 text-sm">
      <button className="flex w-full items-start justify-between gap-3 text-left" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <span className="min-w-0">
          <span className="block truncate font-medium text-slate-900">{run.question}</span>
          <span className="text-xs text-slate-500">{fmtDate(run.started_at, true)} · {run.duration_ms ?? "—"} ms</span>
        </span>
        <span className="flex shrink-0 items-center gap-2">
          <Badge tone={STATUS_TONE[run.status] || "slate"}>{run.status}</Badge>
          {open ? <ChevronUp size={16} aria-hidden="true" /> : <ChevronDown size={16} aria-hidden="true" />}
        </span>
      </button>
      {run.error && <p className="mt-2 text-xs text-red-700">{run.error}</p>}
      {open && (
        <ol className="mt-3 space-y-2 border-l border-slate-200 pl-4" data-testid="run-trace">
          {(run.trace || []).map((t, i) => (
            <li key={i} className="relative">
              <span className="absolute -left-[22px] top-0.5 bg-white">
                {t.status === "ok" ? <CheckCircle2 size={14} className="text-emerald-600" aria-label="ok" /> : <XCircle size={14} className="text-red-600" aria-label="failed" />}
              </span>
              <p className="font-medium capitalize text-slate-800">{t.agent} <span className="font-normal text-slate-500">· {t.duration_ms} ms</span></p>
              <p className="text-xs text-slate-600">{t.summary}</p>
              {t.error && <p className="text-xs text-red-700">{t.error}</p>}
            </li>
          ))}
          {!run.trace?.length && <li className="text-xs text-slate-500">No trace recorded.</li>}
        </ol>
      )}
    </li>
  );
}

export default function AgentActivity() {
  const { version } = useApp();
  const status = useAsync(() => api.agentStatus(), [version]);
  const runs = useAsync(() => api.agentActivity(25), [version]);

  return (
    <>
      <PageHeader title="Agent Activity" subtitle="The LangGraph multi-agent workflow: what each agent did for every request.">
        <button className="btn btn-secondary" onClick={() => { status.reload(); runs.reload(); }}>Refresh</button>
      </PageHeader>

      {status.error ? <ErrorBanner error={status.error} onRetry={status.reload} /> : !status.data ? <Spinner /> : (
        <>
          <p className="mb-3 text-sm text-slate-600">
            LLM: {status.data.llm.configured ? <>configured (<span className="font-mono">{status.data.llm.model}</span>)</> : <span className="text-amber-700">not configured — answers use the extractive fallback (set OPENROUTER_API_KEY)</span>}
          </p>
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {status.data.agents.map((a) => (
              <div key={a.name} className="card p-4" data-testid="agent-card">
                <div className="flex items-center gap-2">
                  <Bot size={16} className="text-brand-600" aria-hidden="true" />
                  <h3 className="text-sm font-semibold capitalize">{a.name}</h3>
                  <span className="ml-auto text-xs text-slate-500">{a.runs} run(s){a.errors ? ` · ${a.errors} error(s)` : ""}</span>
                </div>
                <p className="mt-1 text-xs text-slate-600">{a.description}</p>
                <p className="mt-2 text-xs text-slate-500">
                  {a.last ? <>Last: <Badge tone={STATUS_TONE[a.last.status] || "slate"}>{a.last.status}</Badge> {timeAgo(a.last.at)} — {a.last.summary}</> : "Has not run yet."}
                </p>
              </div>
            ))}
          </div>
        </>
      )}

      <Card title="Recent runs" className="mt-6" padded={false}>
        {runs.error ? <div className="p-4"><ErrorBanner error={runs.error} onRetry={runs.reload} /></div>
        : !runs.data ? <div className="p-4"><Spinner /></div>
        : runs.data.items.length === 0 ? <EmptyState title="No agent runs yet">Ask a question in the AI Assistant to see the workflow trace here.</EmptyState>
        : <ul className="divide-y divide-slate-100">{runs.data.items.map((r) => <Run key={r.run_id} run={r} />)}</ul>}
      </Card>
    </>
  );
}
