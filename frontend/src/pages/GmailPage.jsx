import { useState } from "react";
import { ExternalLink, Loader2, Search, Sparkles } from "lucide-react";
import { api } from "../services/api";
import { useAsync } from "../hooks/useAsync";
import { useApp } from "../context/AppContext";
import { Badge, Card, EmptyState, ErrorBanner, PageHeader, Select, Spinner } from "../components/ui";
import { AnswerText } from "../components/ChatMessage";
import { FindingsList, WarningList } from "../components/Findings";
import { SourceCard } from "../components/SourceCard";
import { fmtDate } from "../services/format";

const PERIODS = [
  { value: "7", label: "Last 7 days" },
  { value: "30", label: "Last 30 days" },
  { value: "90", label: "Last 90 days" },
];

export default function GmailPage() {
  const { integrations, version } = useApp();
  const connected = integrations?.gmail?.connected;
  const [view, setView] = useState("threads");
  const [term, setTerm] = useState("");
  const [applied, setApplied] = useState("");
  const [days, setDays] = useState("30");
  const [summary, setSummary] = useState(null);
  const [summarizing, setSummarizing] = useState(false);
  const [sumError, setSumError] = useState(null);

  // Gmail search syntax is supported (e.g. from:alice subject:release); the period becomes newer_than:Nd.
  const query = `${applied} newer_than:${days}d`.trim();
  const list = useAsync(async () => {
    if (!connected) return { items: [] };
    return view === "threads" ? api.threads({ q: query, limit: 30 }) : api.messages({ q: query, limit: 30 });
  }, [connected, view, query, version]);

  const runSummary = async () => {
    setSummarizing(true);
    setSumError(null);
    try {
      setSummary(await api.gmailSummary(Number(days)));
    } catch (e) {
      setSumError(e);
    } finally {
      setSummarizing(false);
    }
  };

  return (
    <>
      <PageHeader title="Gmail Intelligence" subtitle="Project email threads read live through the Gmail MCP server (read-only access).">
        <button className="btn btn-primary" onClick={runSummary} disabled={summarizing}>
          {summarizing ? <Loader2 size={14} className="animate-spin" aria-hidden="true" /> : <Sparkles size={14} aria-hidden="true" />}
          Summarise discussions &amp; decisions
        </button>
      </PageHeader>

      {!connected && integrations && (
        <div className="card mb-4"><EmptyState title="Gmail is not connected">Connect your Google account in Settings (read-only OAuth 2.0) to see email data.</EmptyState></div>
      )}

      <form className="mb-4 flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); setApplied(term.trim()); }}>
        <div className="relative min-w-[220px] flex-1">
          <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" aria-hidden="true" />
          <input className="input !pl-9" placeholder="Search emails, e.g. release  or  from:alice subject:bug" aria-label="Search emails" value={term} onChange={(e) => setTerm(e.target.value)} />
        </div>
        <Select label="Period" value={days} onChange={setDays} options={PERIODS} />
        <Select label="View" value={view} onChange={setView} options={[{ value: "threads", label: "Threads" }, { value: "messages", label: "Messages" }]} />
        <button className="btn btn-secondary" type="submit">Search</button>
      </form>

      {(summary || sumError) && (
        <Card title={`Email discussion summary (last ${summary?.days ?? days} days)`} className="mb-4">
          <ErrorBanner error={sumError} />
          {summary && (
            <div className="space-y-3 text-sm">
              <AnswerText text={summary.answer} />
              <WarningList warnings={summary.warnings} conflicts={summary.conflicts} />
              {summary.findings.some((f) => f.kind === "decision") && (
                <div>
                  <p className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500">Important decisions</p>
                  <FindingsList findings={summary.findings.filter((f) => f.kind === "decision")} />
                </div>
              )}
              {summary.sources.length > 0 && (
                <div className="grid gap-2 md:grid-cols-2">
                  {summary.sources.filter((s) => s.cited).slice(0, 6).map((s) => <SourceCard key={s.ref} source={s} compact />)}
                </div>
              )}
            </div>
          )}
        </Card>
      )}

      <Card padded={false}>
        {list.error ? <div className="p-4"><ErrorBanner error={list.error} onRetry={list.reload} /></div>
        : list.loading && !list.data ? <div className="p-4"><Spinner /></div>
        : list.data.items.length === 0 ? <EmptyState title="No emails found">{connected ? "No messages match this search and period." : "Connect Gmail to see messages."}</EmptyState>
        : (
          <ul className="divide-y divide-slate-100">
            {list.data.items.map((it) => (
              <li key={it.id} className="p-4">
                <div className="flex flex-wrap items-center gap-2">
                  <a href={it.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 font-medium text-slate-900 hover:text-brand-600">
                    {it.subject || "(no subject)"} <ExternalLink size={12} aria-hidden="true" />
                  </a>
                  {view === "threads" && <Badge tone="blue">{it.message_count} message(s)</Badge>}
                </div>
                <p className="mt-1 text-xs text-slate-500">
                  {view === "threads"
                    ? `${it.participants?.join(", ")} · ${fmtDate(it.first_date)} – ${fmtDate(it.last_date)}`
                    : `From ${it.from} · To ${it.to} · ${fmtDate(it.date, true)}`}
                </p>
                <p className="mt-1 line-clamp-2 text-sm text-slate-600">{it.preview || it.snippet}</p>
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}
