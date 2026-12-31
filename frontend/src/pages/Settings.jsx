import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { CheckCircle2, Github, Loader2, Mail, RefreshCw, ShieldCheck, Unplug } from "lucide-react";
import { api } from "../services/api";
import { useAsync } from "../hooks/useAsync";
import { useApp } from "../context/AppContext";
import { Badge, Card, ErrorBanner, PageHeader } from "../components/ui";
import { timeAgo } from "../services/format";

function Banner({ tone, children }) {
  const cls = tone === "ok" ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-red-200 bg-red-50 text-red-800";
  return <div role="status" className={`mb-4 rounded-lg border p-3 text-sm ${cls}`}>{children}</div>;
}

function Facts({ s }) {
  return (
    <dl className="mt-3 space-y-1 text-xs text-slate-600">
      <div className="flex gap-2"><dt className="w-28 shrink-0 text-slate-500">Authentication</dt><dd>{s.auth_method}</dd></div>
      {s.credential_source && <div className="flex gap-2"><dt className="w-28 shrink-0 text-slate-500">Credential</dt><dd>{s.credential_source === "environment" ? "from server environment variable" : "stored encrypted on the server"}</dd></div>}
      <div className="flex gap-2"><dt className="w-28 shrink-0 text-slate-500">Data sources</dt><dd>{s.data_sources?.join(", ")}</dd></div>
      <div className="flex gap-2"><dt className="w-28 shrink-0 text-slate-500">Last sync</dt><dd>{s.last_sync_at ? timeAgo(s.last_sync_at) : "never"}</dd></div>
      {s.sync_stats?.documents != null && <div className="flex gap-2"><dt className="w-28 shrink-0 text-slate-500">Indexed</dt><dd>{s.sync_stats.documents} documents</dd></div>}
    </dl>
  );
}

export default function Settings() {
  const { integrations, integrationsError, refreshIntegrations, knowledge, syncing, startSync, syncError, dataChanged } = useApp();
  const [params, setParams] = useSearchParams();
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const health = useAsync(() => api.health(), []);

  // result of the Google OAuth redirect (?gmail=connected | error&message=...)
  useEffect(() => {
    const g = params.get("gmail");
    if (!g) return;
    setNotice(g === "connected" ? { tone: "ok", text: "Gmail connected (read-only)." } : { tone: "error", text: `Gmail connection failed: ${params.get("message") || "unknown error"}` });
    refreshIntegrations();
    setParams({}, { replace: true });
  }, [params, setParams, refreshIntegrations]);

  const run = async (label, fn) => {
    setBusy(label);
    setError(null);
    setNotice(null);
    try {
      await fn();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  };

  const connectGithub = (e) => {
    e.preventDefault();
    run("github", async () => {
      await api.connectGithub(token.trim());
      setToken("");
      await refreshIntegrations();
      setNotice({ tone: "ok", text: "GitHub connected (read-only)." });
    });
  };
  const connectGmail = () => run("gmail", async () => {
    const { authorization_url } = await api.connectGmail();
    window.location.assign(authorization_url);
  });
  const disconnect = (p) => {
    if (!window.confirm(`Disconnect ${p}? Stored credentials and all ${p} data in the knowledge base will be deleted.`)) return;
    run(`disconnect-${p}`, async () => {
      const r = await api.disconnect(p);
      await refreshIntegrations();
      dataChanged();
      setNotice({ tone: "ok", text: `${p === "github" ? "GitHub" : "Gmail"} disconnected; ${r.documents_removed ?? 0} stored document(s) removed.` });
    });
  };
  const verify = () => run("verify", () => refreshIntegrations(true));

  const gh = integrations?.github;
  const gm = integrations?.gmail;

  return (
    <>
      <PageHeader title="Settings" subtitle="Connect your sources with read-only access, synchronise data and manage stored information.">
        <button className="btn btn-secondary" onClick={verify} disabled={busy === "verify"}>
          {busy === "verify" ? <Loader2 size={14} className="animate-spin" aria-hidden="true" /> : <ShieldCheck size={14} aria-hidden="true" />}
          Verify connections
        </button>
      </PageHeader>

      {notice && <Banner tone={notice.tone}>{notice.text}</Banner>}
      <div className="mb-4 space-y-2"><ErrorBanner error={error || integrationsError} /></div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Card title={<span className="inline-flex items-center gap-2"><Github size={16} aria-hidden="true" /> GitHub</span>}
          action={gh && <Badge tone={gh.connected ? "green" : "slate"}>{gh.connected ? "Connected" : "Disconnected"}</Badge>}>
          {gh ? (
            <>
              {gh.connected ? (
                <p className="flex items-center gap-2 text-sm text-slate-700"><CheckCircle2 size={16} className="text-emerald-600" aria-hidden="true" />
                  Signed in as <strong>{gh.account?.login || "unknown account"}</strong></p>
              ) : (
                <form onSubmit={connectGithub} className="space-y-2">
                  <label className="text-sm font-medium text-slate-700" htmlFor="gh-token">Personal access token</label>
                  <input id="gh-token" type="password" autoComplete="off" className="input" placeholder="ghp_… or github_pat_…" value={token} onChange={(e) => setToken(e.target.value)} />
                  <p className="text-xs text-slate-500">Use a read-only token (fine-grained: Contents, Issues, Pull requests, Metadata = read; classic: <code>repo</code> or <code>public_repo</code> read scope). It is validated, then stored encrypted on the server and never returned to the browser.</p>
                  <button className="btn btn-primary" type="submit" disabled={token.trim().length < 20 || busy === "github"}>
                    {busy === "github" && <Loader2 size={14} className="animate-spin" aria-hidden="true" />} Connect GitHub
                  </button>
                </form>
              )}
              <Facts s={gh} />
              {gh.last_error && <p className="mt-2 text-xs text-red-700">Last error: {gh.last_error}</p>}
              {gh.needs_reauth && <p className="mt-2 text-xs text-amber-700">The stored credential was rejected. Reconnect with a new token.</p>}
              {gh.connected && (
                <div className="mt-3 flex gap-2">
                  <button className="btn btn-danger" onClick={() => disconnect("github")} disabled={Boolean(busy)}><Unplug size={14} aria-hidden="true" /> Disconnect</button>
                </div>
              )}
              {gh.credential_source === "environment" && <p className="mt-2 text-xs text-slate-500">This token comes from the server's GITHUB_TOKEN variable; disconnecting removes synced data, but remove the variable to revoke access.</p>}
            </>
          ) : <p className="text-sm text-slate-500">Loading…</p>}
        </Card>

        <Card title={<span className="inline-flex items-center gap-2"><Mail size={16} aria-hidden="true" /> Gmail</span>}
          action={gm && <Badge tone={gm.connected ? "green" : "slate"}>{gm.connected ? "Connected" : "Disconnected"}</Badge>}>
          {gm ? (
            <>
              {gm.connected ? (
                <p className="flex items-center gap-2 text-sm text-slate-700"><CheckCircle2 size={16} className="text-emerald-600" aria-hidden="true" />
                  Signed in as <strong>{gm.account?.email || "unknown account"}</strong></p>
              ) : (
                <div className="space-y-2">
                  <p className="text-sm text-slate-600">Uses Google OAuth 2.0 with the read-only <code>gmail.readonly</code> scope. You will be redirected to Google to approve access.</p>
                  {!gm.configured && <p className="rounded-md bg-amber-50 p-2 text-xs text-amber-900">Gmail is not configured on the server. Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in <code>.env</code> and restart the backend (see README).</p>}
                  <button className="btn btn-primary" onClick={connectGmail} disabled={!gm.configured || busy === "gmail"}>
                    {busy === "gmail" && <Loader2 size={14} className="animate-spin" aria-hidden="true" />} Connect Gmail
                  </button>
                </div>
              )}
              <Facts s={gm} />
              {gm.last_error && <p className="mt-2 text-xs text-red-700">Last error: {gm.last_error}</p>}
              {gm.needs_reauth && <p className="mt-2 text-xs text-amber-700">Google authorisation expired or was revoked. Reconnect Gmail.</p>}
              {gm.connected && (
                <div className="mt-3 flex gap-2">
                  <button className="btn btn-danger" onClick={() => disconnect("gmail")} disabled={Boolean(busy)}><Unplug size={14} aria-hidden="true" /> Disconnect &amp; revoke</button>
                </div>
              )}
            </>
          ) : <p className="text-sm text-slate-500">Loading…</p>}
        </Card>
      </div>

      <Card title="Synchronisation" className="mt-6">
        <p className="text-sm text-slate-600">Fetches data through the MCP servers, normalises, chunks, embeds and stores it in Qdrant.</p>
        <div className="mt-3 flex flex-wrap gap-2">
          <button className="btn btn-primary" onClick={() => startSync({})} disabled={syncing || !(gh?.connected || gm?.connected)}>
            {syncing ? <Loader2 size={14} className="animate-spin" aria-hidden="true" /> : <RefreshCw size={14} aria-hidden="true" />} Sync all connected sources
          </button>
          <button className="btn btn-secondary" onClick={() => startSync({ sources: ["github"] })} disabled={syncing || !gh?.connected}>GitHub only</button>
          <button className="btn btn-secondary" onClick={() => startSync({ sources: ["gmail"] })} disabled={syncing || !gm?.connected}>Gmail only</button>
        </div>
        {syncing && <p className="mt-3 text-sm text-slate-600" role="status">{knowledge?.sync?.message}</p>}
        <div className="mt-3"><ErrorBanner error={syncError} /></div>
        {knowledge?.sync?.results && Object.entries(knowledge.sync.results).map(([src, r]) => (
          <div key={src} className="mt-2 text-xs">
            <span className="font-medium capitalize">{src}: </span>
            {r.ok ? <span className="text-emerald-700">{r.documents} documents, {r.chunks} chunks indexed</span> : <span className="text-red-700">{r.error}</span>}
            {r.errors?.length > 0 && <ul className="ml-4 list-disc text-amber-800">{r.errors.map((e, i) => <li key={i}>{e}</li>)}</ul>}
          </div>
        ))}
      </Card>

      <Card title="System" className="mt-6">
        {health.data ? (
          <ul className="space-y-1 text-sm text-slate-700">
            <li>Backend: <Badge tone="green">{health.data.status}</Badge></li>
            <li>Vector store: <Badge tone={health.data.vector_store?.ok ? "green" : "red"}>{health.data.vector_store?.ok ? "healthy" : "unavailable"}</Badge></li>
            <li>Embedding model: <span className="font-mono text-xs">{health.data.embedding_model}</span></li>
            <li>LLM: {health.data.llm_configured ? <Badge tone="green">configured via OpenRouter</Badge> : <span className="text-amber-700">not configured (set OPENROUTER_API_KEY)</span>}</li>
          </ul>
        ) : health.error ? <ErrorBanner error={health.error} onRetry={health.reload} /> : <p className="text-sm text-slate-500">Checking…</p>}
      </Card>
    </>
  );
}
