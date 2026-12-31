import { api } from "../services/api";
import { useAsync } from "../hooks/useAsync";
import { useApp } from "../context/AppContext";
import { Card, EmptyState, ErrorBanner, PageHeader, Spinner } from "../components/ui";
import { SourceCard } from "../components/SourceCard";
import { FindingsList, WarningList } from "../components/Findings";
import { AnswerText } from "../components/ChatMessage";
import { fmtDate } from "../services/format";

export default function Evidence() {
  const { version } = useApp();
  const ev = useAsync(() => api.evidence(30), [version]);

  return (
    <>
      <PageHeader title="Evidence & Sources" subtitle="The verified evidence behind recent answers: platform, original title, excerpt, date and link.">
        <button className="btn btn-secondary" onClick={ev.reload}>Refresh</button>
      </PageHeader>
      {ev.error ? <ErrorBanner error={ev.error} onRetry={ev.reload} /> : !ev.data ? <Spinner /> : ev.data.items.length === 0 ? (
        <div className="card"><EmptyState title="No evidence recorded yet">Ask the AI Assistant a question; the sources used to answer it will appear here.</EmptyState></div>
      ) : (
        <div className="space-y-4">
          {ev.data.items.map((item) => (
            <Card key={item.message_id} title={fmtDate(item.created_at, true)}>
              <div className="mb-3 text-sm"><AnswerText text={item.answer} /></div>
              <WarningList warnings={item.warnings} />
              <div className="mt-3 grid gap-2 md:grid-cols-2">
                {item.sources.map((s) => <SourceCard key={s.ref} source={s} />)}
              </div>
              {item.findings.length > 0 && (
                <div className="mt-3">
                  <p className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500">Verified findings</p>
                  <FindingsList findings={item.findings} />
                </div>
              )}
            </Card>
          ))}
        </div>
      )}
    </>
  );
}
