import { Link } from "react-router-dom";
import { CircleDot, FolderGit2, GitCommit, GitPullRequest, Mail, MailOpen } from "lucide-react";
import { api } from "../services/api";
import { useAsync } from "../hooks/useAsync";
import { useApp } from "../context/AppContext";
import { Card, EmptyState, ErrorBanner, PageHeader, Spinner, StatCard } from "../components/ui";
import { ActivityList } from "../components/ActivityList";
import { ContributorsChart, StatePie, TimelineChart } from "../components/Charts";
import { num, timeAgo } from "../services/format";

export default function Overview() {
  const { version, integrations } = useApp();
  const ov = useAsync(() => api.overview(), [version]);
  const act = useAsync(() => api.activity(30), [version]);

  if (ov.loading && !ov.data) return <Spinner label="Loading overview…" />;
  if (ov.error && !ov.data) return <ErrorBanner error={ov.error} onRetry={ov.reload} />;
  const o = ov.data;
  const t = o.totals;
  const anyConnected = integrations?.github?.connected || integrations?.gmail?.connected;

  return (
    <>
      <PageHeader title="Overview" subtitle="Live statistics computed from the data synchronised from GitHub and Gmail." />
      {!o.has_data && (
        <div className="card mb-6">
          <EmptyState title="No data has been synchronised yet">
            {anyConnected
              ? "Press Sync in the top bar to fetch your GitHub and Gmail data into the knowledge base."
              : "Connect GitHub and/or Gmail in Settings, then run a sync. No statistics are shown until real data has been retrieved."}
          </EmptyState>
          <div className="pb-6 text-center">
            <Link to="/settings" className="btn btn-primary">
              Go to Settings
            </Link>
          </div>
        </div>
      )}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <StatCard label="Repositories" value={num(t.repositories)} icon={FolderGit2} />
        <StatCard label="Commits" value={num(t.commits)} icon={GitCommit} tone="sky" />
        <StatCard label="Open issues" value={num(t.open_issues)} icon={CircleDot} tone="amber" hint={`${num(t.issues)} issues in total`} />
        <StatCard label="Pull requests" value={num(t.pull_requests)} icon={GitPullRequest} tone="green" hint={`${num(t.open_pull_requests)} open`} />
        <StatCard label="Email threads" value={num(t.email_threads)} icon={Mail} tone="rose" />
        <StatCard label="Emails processed" value={num(t.emails)} icon={MailOpen} tone="rose" />
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card title="Activity (last 30 days)" className="lg:col-span-2">
          {act.error ? <ErrorBanner error={act.error} onRetry={act.reload} /> : act.data ? <TimelineChart timeline={act.data.timeline} /> : <Spinner />}
        </Card>
        <Card title="Integration status">
          <ul className="space-y-3 text-sm">
            {["github", "gmail"].map((p) => {
              const s = integrations?.[p];
              const sync = o.sync?.[p];
              return (
                <li key={p} className="rounded-lg border border-slate-200 p-3">
                  <div className="flex items-center justify-between">
                    <span className="font-medium capitalize">{p}</span>
                    <span className={`text-xs font-medium ${s?.connected ? "text-emerald-700" : "text-slate-500"}`}>
                      {s?.connected ? "Connected" : "Not connected"}
                    </span>
                  </div>
                  <p className="mt-1 text-xs text-slate-500">Last sync: {sync?.last_success_at ? timeAgo(sync.last_success_at) : "never"}</p>
                  {sync?.last_error && <p className="mt-1 text-xs text-red-700">{sync.last_error}</p>}
                </li>
              );
            })}
          </ul>
        </Card>
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card title="Recent development activity">
          <ActivityList items={o.recent_activity} empty="No GitHub activity synced" />
        </Card>
        <Card title="Recent project discussions">
          <ActivityList items={o.recent_discussions} empty="No email discussions synced" />
        </Card>
        <Card title="Latest project updates">
          <ActivityList items={o.latest_updates} empty="No updates yet" />
        </Card>
      </div>

      {act.data && (
        <div className="mt-6 grid gap-6 lg:grid-cols-3">
          <Card title="Commits per contributor" className="lg:col-span-1">
            {act.data.contributors.length ? <ContributorsChart contributors={act.data.contributors} /> : <EmptyState title="No commits in this window" />}
          </Card>
          <Card title="Issues by state">
            {act.data.issue_states.length ? <StatePie data={act.data.issue_states} label="Issues by state" /> : <EmptyState title="No issues" />}
          </Card>
          <Card title="Pull requests by state">
            {act.data.pull_request_states.length ? <StatePie data={act.data.pull_request_states} label="Pull requests by state" /> : <EmptyState title="No pull requests" />}
          </Card>
        </div>
      )}
    </>
  );
}
