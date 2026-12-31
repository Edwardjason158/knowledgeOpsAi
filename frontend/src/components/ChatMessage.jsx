import { useState } from "react";
import { Bot, ChevronDown, ChevronUp, User } from "lucide-react";
import { SourceCard } from "./SourceCard";
import { FindingsList, WarningList } from "./Findings";
import { Badge } from "./ui";

/** Turn "[E1]" markers in an answer into citation chips. */
export function AnswerText({ text }) {
  const parts = text.split(/(\[E\d+\])/g);
  return (
    <p className="whitespace-pre-wrap break-words leading-relaxed">
      {parts.map((p, i) =>
        /^\[E\d+\]$/.test(p) ? (
          <span key={i} className="mx-0.5 rounded bg-brand-50 px-1 font-mono text-xs text-brand-700" data-testid="citation-chip">
            {p.slice(1, -1)}
          </span>
        ) : (
          <span key={i}>{p}</span>
        ),
      )}
    </p>
  );
}

function Details({ message }) {
  const [open, setOpen] = useState(false);
  const sources = message.sources || [];
  const cited = sources.filter((s) => s.cited);
  const shown = cited.length ? cited : sources.slice(0, 4);
  const extra = sources.filter((s) => !shown.includes(s));
  const findings = message.findings || [];
  return (
    <div className="mt-3 space-y-3">
      <WarningList warnings={message.warnings} conflicts={message.conflicts} />
      {shown.length > 0 ? (
        <div>
          <p className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500">
            {cited.length ? "Cited sources" : "Retrieved sources (not cited in the answer)"}
          </p>
          <div className="grid gap-2 md:grid-cols-2">
            {shown.map((s) => (
              <SourceCard key={s.ref} source={s} />
            ))}
          </div>
        </div>
      ) : (
        <p className="rounded-md bg-slate-50 px-3 py-2 text-xs text-slate-600">
          No supporting evidence was retrieved, so this answer could not be verified.
        </p>
      )}
      {(findings.length > 0 || extra.length > 0) && (
        <button className="btn btn-secondary !py-1 text-xs" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
          {open ? <ChevronUp size={14} aria-hidden="true" /> : <ChevronDown size={14} aria-hidden="true" />}
          {open ? "Hide" : "Show"} analysis details ({findings.length} findings, {extra.length} more sources)
        </button>
      )}
      {open && (
        <div className="space-y-3">
          <FindingsList findings={findings} />
          {extra.length > 0 && (
            <div className="grid gap-2 md:grid-cols-2">
              {extra.map((s) => (
                <SourceCard key={s.ref} source={s} compact />
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function ChatMessage({ message }) {
  const user = message.role === "user";
  return (
    <div className={`flex gap-3 ${user ? "flex-row-reverse" : ""}`} data-testid={`msg-${message.role}`}>
      <span className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full ${user ? "bg-slate-800 text-white" : "bg-brand-600 text-white"}`}>
        {user ? <User size={16} aria-hidden="true" /> : <Bot size={16} aria-hidden="true" />}
      </span>
      <div className={`min-w-0 max-w-[92%] rounded-2xl px-4 py-3 text-sm ${user ? "bg-slate-800 text-white" : "border border-slate-200 bg-white text-slate-800"}`}>
        {user ? <p className="whitespace-pre-wrap break-words">{message.content}</p> : <AnswerText text={message.content} />}
        {!user && message.degraded && (
          <div className="mt-2">
            <Badge tone="amber">Degraded answer</Badge>
          </div>
        )}
        {!user && !message.error && <Details message={message} />}
      </div>
    </div>
  );
}
