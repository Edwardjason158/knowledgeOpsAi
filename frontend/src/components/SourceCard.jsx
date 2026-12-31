import { BadgeCheck, ExternalLink, ShieldAlert } from "lucide-react";
import { Badge } from "./ui";
import { SourceBadge } from "./SourceBadge";
import { fmtDate } from "../services/format";

/** One piece of evidence: platform, original title/subject, excerpt, date, reference link, verification state. */
export function SourceCard({ source, compact = false }) {
  return (
    <article className="rounded-lg border border-slate-200 bg-white p-3 text-sm" data-testid="source-card">
      <div className="flex flex-wrap items-center gap-2">
        {source.ref && <span className="rounded bg-brand-50 px-1.5 py-0.5 font-mono text-xs text-brand-700">{source.ref}</span>}
        <SourceBadge source={source.source} />
        <Badge tone="slate">{(source.doc_type || "").replace("_", " ")}</Badge>
        {source.verified === true && (
          <span className="inline-flex items-center gap-1 text-xs text-emerald-700">
            <BadgeCheck size={14} aria-hidden="true" /> verified
          </span>
        )}
        {source.verified === false && (
          <span className="inline-flex items-center gap-1 text-xs text-red-700">
            <ShieldAlert size={14} aria-hidden="true" /> could not be verified
          </span>
        )}
        <span className="ml-auto text-xs text-slate-500">{fmtDate(source.timestamp)}</span>
      </div>
      <h4 className="mt-2 font-medium text-slate-900">{source.title}</h4>
      {!compact && source.excerpt && <p className="mt-1 line-clamp-3 text-slate-600">{source.excerpt}</p>}
      {source.metadata?.senders?.length > 0 && (
        <p className="mt-1 text-xs text-slate-500">From: {source.metadata.senders.join(", ")}</p>
      )}
      {source.url ? (
        <a
          href={source.url}
          target="_blank"
          rel="noopener noreferrer"
          className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-brand-600 hover:underline"
        >
          Open original <ExternalLink size={12} aria-hidden="true" />
        </a>
      ) : (
        <p className="mt-2 text-xs text-slate-400">No public link available for this item.</p>
      )}
    </article>
  );
}
