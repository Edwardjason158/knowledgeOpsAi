import { Github, Mail } from "lucide-react";

export function SourceBadge({ source }) {
  const gh = source === "github";
  const Icon = gh ? Github : Mail;
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ${
        gh ? "bg-slate-800 text-white" : "bg-rose-100 text-rose-800"
      }`}
    >
      <Icon size={12} aria-hidden="true" />
      {gh ? "GitHub" : "Gmail"}
    </span>
  );
}
