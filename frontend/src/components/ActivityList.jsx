import { ExternalLink } from "lucide-react";
import { SourceBadge } from "./SourceBadge";
import { StateBadge, EmptyState } from "./ui";
import { timeAgo } from "../services/format";

/** Timeline of normalized documents (overview recent_activity / recent_discussions / latest_updates). */
export function ActivityList({ items = [], empty = "Nothing to show yet." }) {
  if (!items.length) return <EmptyState title={empty} />;
  return (
    <ol className="relative space-y-4 border-l border-slate-200 pl-4" data-testid="activity-list">
      {items.map((it) => (
        <li key={it.doc_id} className="relative">
          <span
            className={`absolute -left-[21px] top-1.5 h-2.5 w-2.5 rounded-full ring-4 ring-white ${
              it.source === "github" ? "bg-slate-700" : "bg-rose-500"
            }`}
            aria-hidden="true"
          />
          <div className="flex flex-wrap items-center gap-2">
            <SourceBadge source={it.source} />
            <StateBadge state={it.state} />
            <span className="text-xs text-slate-500">{timeAgo(it.timestamp)}</span>
          </div>
          <p className="mt-1 text-sm font-medium text-slate-900">
            {it.url ? (
              <a href={it.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 hover:text-brand-600">
                {it.title} <ExternalLink size={12} aria-hidden="true" />
              </a>
            ) : (
              it.title
            )}
          </p>
          <p className="text-xs text-slate-500">
            {[it.repo, it.author && `by ${it.author}`, it.senders?.length && `from ${it.senders.join(", ")}`,
              it.message_count && `${it.message_count} message(s)`].filter(Boolean).join(" · ")}
          </p>
        </li>
      ))}
    </ol>
  );
}
