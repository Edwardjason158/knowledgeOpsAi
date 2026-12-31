import { useState } from "react";
import { ExternalLink, GitBranch, Star } from "lucide-react";
import { api } from "../services/api";
import { useAsync } from "../hooks/useAsync";
import { useApp } from "../context/AppContext";
import { Badge, Card, EmptyState, ErrorBanner, PageHeader, Select, Spinner, StateBadge } from "../components/ui";
import { fmtDate } from "../services/format";

const TABS = [
  { id: "repositories", label: "Repositories" },
  { id: "commits", label: "Commits" },
  { id: "issues", label: "Issues" },
  { id: "pulls", label: "Pull requests" },
  { id: "contributors", label: "Contributors" },
];

function Ext({ href, children }) {
  if (!href) return <span>{children}</span>;
  return (
    <a href={href} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 font-medium text-slate-900 hover:text-brand-600">
      {children} <ExternalLink size={12} aria-hidden="true" />
    </a>
  );
}

function Rows({ items, empty, render }) {
  if (!items.length) return <EmptyState title={empty} />;
  return <ul className="divide-y divide-slate-100">{items.map(render)}</ul>;
}

export default function GitHubPage() {
  const { integrations, version } = useApp();
  const [tab, setTab] = useState("repositories");
  const [repo, setRepo] = useState("");
  const [state, setState] = useState("all");
  const [since, setSince] = useState("");
  const connected = integrations?.github?.connected;

  const repos = useAsync(() => (connected ? api.repositories() : Promise.resolve({ items: [] })), [connected, version]);
  const params = { repo: repo || undefined, since: since || undefined, limit: 50 };
  const list = useAsync(async () => {
    if (!connected) return { items: [] };
    if (tab === "commits") return api.commits(params);
    if (tab === "issues") return api.issues({ ...params, state });
    if (tab === "pulls") return api.pullRequests({ ...params, state });
    if (tab === "contributors") return api.contributors({ repo: repo || undefined });
    return { items: [] };
  }, [tab, repo, state, since, connected, version]);

  const repoOptions = [{ value: "", label: "All repositories" }, ...(repos.data?.items || []).map((r) => ({ value: r.full_name, label: r.full_name }))];

  return (
    <>
      <PageHeader title="GitHub Intelligence" subtitle="Repositories, commits, issues, pull requests and contributors, read live through the GitHub MCP server." />
      {!connected && integrations && (
        <div className="card mb-4"><EmptyState title="GitHub is not connected">Add a read-only personal access token in Settings to see repository data here.</EmptyState></div>
      )}

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="flex flex-wrap gap-1 rounded-lg bg-slate-100 p-1" role="tablist">
          {TABS.map((t) => (
            <button key={t.id} role="tab" aria-selected={tab === t.id} onClick={() => setTab(t.id)}
              className={`rounded-md px-3 py-1.5 text-sm font-medium ${tab === t.id ? "bg-white text-slate-900 shadow-sm" : "text-slate-600 hover:text-slate-900"}`}>
              {t.label}
            </button>
          ))}
        </div>
        {tab !== "repositories" && <Select label="Repository" value={repo} onChange={setRepo} options={repoOptions} />}
        {(tab === "issues" || tab === "pulls") && (
          <Select label="Status" value={state} onChange={setState}
            options={[{ value: "all", label: "All states" }, { value: "open", label: "Open" }, { value: "closed", label: "Closed" }]} />
        )}
        {["commits", "issues", "pulls"].includes(tab) && (
          <label className="flex items-center gap-2 text-sm text-slate-600">
            Since
            <input type="date" className="input !w-auto" value={since} onChange={(e) => setSince(e.target.value)} aria-label="Since date" />
          </label>
        )}
      </div>

      <Card padded={false}>
        {tab === "repositories" ? (
          repos.error ? <div className="p-4"><ErrorBanner error={repos.error} onRetry={repos.reload} /></div>
          : repos.loading ? <div className="p-4"><Spinner /></div>
          : <Rows items={repos.data.items} empty="No repositories available" render={(r) => (
              <li key={r.full_name} className="p-4">
                <div className="flex flex-wrap items-center gap-2">
                  <Ext href={r.url}>{r.full_name}</Ext>
                  {r.private && <Badge>private</Badge>}
                  {r.archived && <Badge tone="amber">archived</Badge>}
                  {r.synced && <Badge tone="green">synced</Badge>}
                </div>
                {r.description && <p className="mt-1 text-sm text-slate-600">{r.description}</p>}
                <p className="mt-1 flex flex-wrap items-center gap-3 text-xs text-slate-500">
                  {r.language && <span>{r.language}</span>}
                  <span className="inline-flex items-center gap-1"><Star size={12} aria-hidden="true" />{r.stars}</span>
                  <span className="inline-flex items-center gap-1"><GitBranch size={12} aria-hidden="true" />{r.default_branch}</span>
                  <span>{r.open_issues_count} open issues/PRs</span>
                  <span>Updated {fmtDate(r.pushed_at || r.updated_at)}</span>
                </p>
              </li>
            )} />
        ) : list.error ? (
          <div className="p-4"><ErrorBanner error={list.error} onRetry={list.reload} /></div>
        ) : list.loading && !list.data ? (
          <div className="p-4"><Spinner /></div>
        ) : tab === "commits" ? (
          <Rows items={list.data.items} empty="No commits match these filters" render={(c) => (
            <li key={c.sha} className="p-4">
              <Ext href={c.url}>{c.message.split("\n")[0]}</Ext>
              <p className="mt-1 text-xs text-slate-500">
                <span className="font-mono">{c.sha.slice(0, 7)}</span> · {c.author_name || c.author_login} · {fmtDate(c.date, true)} · {c.repo}
              </p>
            </li>
          )} />
        ) : tab === "contributors" ? (
          <Rows items={list.data.items} empty="No contributors found" render={(c) => (
            <li key={c.login} className="flex items-center justify-between p-4">
              <Ext href={c.url}>{c.login}</Ext>
              <span className="text-sm text-slate-500">{c.contributions} contributions{c.repos?.length ? ` · ${c.repos.join(", ")}` : ""}</span>
            </li>
          )} />
        ) : (
          <Rows items={list.data.items} empty={`No ${tab === "issues" ? "issues" : "pull requests"} match these filters`} render={(i) => (
            <li key={`${i.repo}#${i.number}`} className="p-4">
              <div className="flex flex-wrap items-center gap-2">
                <Ext href={i.url}>#{i.number} {i.title}</Ext>
                <StateBadge state={i.merged_at ? "merged" : i.state} />
                {i.draft && <Badge>draft</Badge>}
                {i.labels?.map((l) => <Badge key={l} tone="blue">{l}</Badge>)}
              </div>
              <p className="mt-1 text-xs text-slate-500">
                {i.repo} · opened by {i.author} on {fmtDate(i.created_at)} · updated {fmtDate(i.updated_at)} · {i.comments} comment(s)
                {i.assignees?.length ? ` · assigned to ${i.assignees.join(", ")}` : ""}
                {i.head ? ` · ${i.head} → ${i.base}` : ""}
              </p>
            </li>
          )} />
        )}
      </Card>
    </>
  );
}
