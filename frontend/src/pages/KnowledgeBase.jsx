import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Database, Loader2, RefreshCw, Search, Trash2 } from "lucide-react";
import { api } from "../services/api";
import { useAsync } from "../hooks/useAsync";
import { useApp } from "../context/AppContext";
import { Badge, Card, EmptyState, ErrorBanner, PageHeader, Select, Spinner, StatCard } from "../components/ui";
import { SourceBadge } from "../components/SourceBadge";
import { SourceCard } from "../components/SourceCard";
import { fmtDate, num, timeAgo } from "../services/format";

const SOURCES = [{ value: "", label: "All sources" }, { value: "github", label: "GitHub" }, { value: "gmail", label: "Gmail" }];
const TYPES = [
  { value: "", label: "All types" }, { value: "repository", label: "Repository" }, { value: "documentation", label: "Documentation" },
  { value: "commit", label: "Commit" }, { value: "issue", label: "Issue" }, { value: "pull_request", label: "Pull request" },
  { value: "email_thread", label: "Email thread" },
];
const DAYS = [{ value: "", label: "Any date" }, { value: "7", label: "Last 7 days" }, { value: "30", label: "Last 30 days" }, { value: "90", label: "Last 90 days" }];

export default function KnowledgeBase() {
  const { knowledge, refreshKnowledge, startSync, syncing, syncError, version, dataChanged } = useApp();
  const [params, setParams] = useSearchParams();
  const urlQ = params.get("q") || "";
  const [q, setQ] = useState(urlQ);
  const [source, setSource] = useState("");
  const [docType, setDocType] = useState("");
  const [days, setDays] = useState("");
  const [results, setResults] = useState(null);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState(null);
  const [resetError, setResetError] = useState(null);
  const [docSource, setDocSource] = useState("");

  useEffect(() => { refreshKnowledge(); }, [refreshKnowledge, version]);

  const runSearch = async (term = q) => {
    const t = term.trim();
    if (t.length < 2) return;
    setSearching(true);
    setSearchError(null);
    try {
      setResults(await api.search({ q: t, source, doc_type: docType, days }));
    } catch (e) {
      setSearchError(e);
    } finally {
      setSearching(false);
    }
  };

  // searches started from the top-bar search box arrive as ?q=
  useEffect(() => {
    if (urlQ) { setQ(urlQ); runSearch(urlQ); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [urlQ]);

  const docs = useAsync(() => api.documents({ source: docSource, limit: 25 }), [docSource, version]);

  const reset = async () => {
    if (!window.confirm("Delete every synchronised document and vector? Your connections stay in place.")) return;
    setResetError(null);
    try {
      await api.resetKnowledge();
      setResults(null);
      dataChanged();
      refreshKnowledge();
    } catch (e) {
      setResetError(e);
    }
  };

  const total = knowledge ? knowledge.sources.github.documents + knowledge.sources.gmail.documents : 0;
  const sync = knowledge?.sync;

  return (
    <>
      <PageHeader title="Knowledge Base" subtitle="Normalised, chunked and embedded GitHub and Gmail documents stored in Qdrant.">
        <button className="btn btn-primary" onClick={() => startSync({})} disabled={syncing}>
          {syncing ? <Loader2 size={14} className="animate-spin" aria-hidden="true" /> : <RefreshCw size={14} aria-hidden="true" />}
          {syncing ? "Syncing…" : "Sync now"}
        </button>
        <button className="btn btn-danger" onClick={reset} disabled={syncing || total === 0}>
          <Trash2 size={14} aria-hidden="true" /> Reset index
        </button>
      </PageHeader>

      <ErrorBanner error={syncError || resetError} />
      {syncing && <p className="mb-3 flex items-center gap-2 text-sm text-slate-600" role="status"><Loader2 size={14} className="animate-spin" aria-hidden="true" /> {sync?.message}</p>}

      {knowledge ? (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatCard label="Documents" value={num(total)} icon={Database} hint={`GitHub ${knowledge.sources.github.documents} · Gmail ${knowledge.sources.gmail.documents}`} />
            <StatCard label="Vectors in Qdrant" value={num(knowledge.vector_store.points)} icon={Database} tone="sky" hint={`${knowledge.vector_store.mode} · ${knowledge.vector_store.ok ? "healthy" : "unavailable"}`} />
            <StatCard label="Embedding model" value={<span className="text-base">{knowledge.embedding_model}</span>} icon={Database} tone="green" />
            <StatCard label="Chunking" value={<span className="text-base">{knowledge.chunking.size} / {knowledge.chunking.overlap}</span>} icon={Database} tone="amber" hint="chunk size / overlap (chars)" />
          </div>
          <div className="mt-3 flex flex-wrap gap-2 text-xs text-slate-600">
            {Object.entries(knowledge.by_type).map(([k, v]) => <Badge key={k}>{k.replace("_", " ")}: {v}</Badge>)}
            {["github", "gmail"].map((s) => (
              <Badge key={s} tone={knowledge.sources[s].state?.last_error ? "red" : "green"}>
                {s}: last sync {knowledge.sources[s].state?.last_success_at ? timeAgo(knowledge.sources[s].state.last_success_at) : "never"}
              </Badge>
            ))}
          </div>
          {["github", "gmail"].map((s) => knowledge.sources[s].state?.last_error && (
            <p key={s} className="mt-2 text-xs text-red-700">{s} sync error: {knowledge.sources[s].state.last_error}</p>
          ))}
          {!knowledge.vector_store.ok && <div className="mt-3"><ErrorBanner error={{ message: "The vector database is not reachable. Check QDRANT_URL or the embedded storage path." }} /></div>}
        </>
      ) : <Spinner />}

      <Card title="Semantic search" className="mt-6">
        <form className="flex flex-wrap items-center gap-2" onSubmit={(e) => { e.preventDefault(); setParams(q.trim() ? { q: q.trim() } : {}); runSearch(); }}>
          <div className="relative min-w-[220px] flex-1">
            <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" aria-hidden="true" />
            <input className="input !pl-9" placeholder="Search by meaning, e.g. login crash fix" aria-label="Semantic search query" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
          <Select label="Source" value={source} onChange={setSource} options={SOURCES} />
          <Select label="Type" value={docType} onChange={setDocType} options={TYPES} />
          <Select label="Date" value={days} onChange={setDays} options={DAYS} />
          <button className="btn btn-primary" type="submit" disabled={searching || q.trim().length < 2}>Search</button>
        </form>
        <div className="mt-4">
          {searching && <Spinner label="Searching…" />}
          <ErrorBanner error={searchError} />
          {results && !searching && (results.items.length === 0
            ? <EmptyState title="No results">Nothing in the knowledge base matched this query and these filters{total === 0 ? " (the knowledge base is empty — run a sync first)" : ""}.</EmptyState>
            : <div className="grid gap-2 md:grid-cols-2" data-testid="search-results">
                {results.items.map((r) => (
                  <div key={r.doc_id}>
                    <SourceCard source={{ ...r, ref: `${Math.round(r.score * 100)}%` }} />
                  </div>
                ))}
              </div>)}
        </div>
      </Card>

      <Card title="Documents" className="mt-6" action={<Select label="Source" value={docSource} onChange={setDocSource} options={SOURCES} />} padded={false}>
        {docs.error ? <div className="p-4"><ErrorBanner error={docs.error} onRetry={docs.reload} /></div>
        : docs.loading && !docs.data ? <div className="p-4"><Spinner /></div>
        : docs.data.items.length === 0 ? <EmptyState title="No documents indexed" />
        : (
          <ul className="divide-y divide-slate-100">
            {docs.data.items.map((d) => (
              <li key={d.doc_id} className="p-4 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <SourceBadge source={d.source} />
                  <Badge>{d.doc_type.replace("_", " ")}</Badge>
                  <span className="text-xs text-slate-500">{fmtDate(d.timestamp)}</span>
                </div>
                <p className="mt-1 font-medium text-slate-900">{d.title}</p>
                <p className="line-clamp-2 text-slate-600">{d.excerpt}</p>
              </li>
            ))}
            <li className="p-3 text-center text-xs text-slate-500">Showing {docs.data.items.length} of {docs.data.total}</li>
          </ul>
        )}
      </Card>
    </>
  );
}
