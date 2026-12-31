import { AlertTriangle, CheckCircle2, HelpCircle, XCircle } from "lucide-react";

const STATUS = {
  verified: { icon: CheckCircle2, cls: "text-emerald-700", label: "Verified" },
  partial: { icon: HelpCircle, cls: "text-amber-700", label: "Partly verified" },
  unsupported: { icon: XCircle, cls: "text-red-700", label: "Unsupported" },
  unchecked: { icon: HelpCircle, cls: "text-slate-500", label: "Not checked" },
};

/** Findings produced by the Analysis agent, each with the Evidence Verification agent's verdict. */
export function FindingsList({ findings = [] }) {
  if (!findings.length) return null;
  return (
    <ul className="space-y-2" data-testid="findings">
      {findings.map((f) => {
        const s = STATUS[f.status] || STATUS.unchecked;
        const Icon = s.icon;
        return (
          <li key={f.id} className="rounded-lg border border-slate-200 bg-white p-3 text-sm">
            <div className="flex items-start gap-2">
              <Icon size={16} className={`mt-0.5 shrink-0 ${s.cls}`} aria-label={s.label} />
              <div className="min-w-0">
                <p className="text-slate-800">{f.claim}</p>
                <p className="mt-1 text-xs text-slate-500">
                  {f.kind.replace("_", " ")} · {s.label}
                  {f.level ? ` · ${f.level} link` : ""}
                  {f.refs?.length ? ` · evidence ${f.refs.join(", ")}` : ""}
                </p>
              </div>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

export function WarningList({ warnings = [], conflicts = [] }) {
  if (!warnings.length && !conflicts.length) return null;
  return (
    <ul className="space-y-1" data-testid="warnings">
      {[...conflicts.map((c) => (typeof c === "string" ? c : c.detail || JSON.stringify(c))), ...warnings].map((w, i) => (
        <li key={i} className="flex items-start gap-2 rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-900">
          <AlertTriangle size={14} className="mt-0.5 shrink-0" aria-hidden="true" /> {w}
        </li>
      ))}
    </ul>
  );
}
