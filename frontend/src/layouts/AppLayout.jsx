import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  Activity, Bot, BookOpenCheck, Database, Github, LayoutDashboard, Loader2, Mail, Menu, RefreshCw, Search,
  Settings as SettingsIcon, X,
} from "lucide-react";
import { useApp } from "../context/AppContext";

export const NAV = [
  { to: "/", label: "Overview", icon: LayoutDashboard, end: true },
  { to: "/assistant", label: "AI Assistant", icon: Bot },
  { to: "/github", label: "GitHub Intelligence", icon: Github },
  { to: "/gmail", label: "Gmail Intelligence", icon: Mail },
  { to: "/knowledge", label: "Knowledge Base", icon: Database },
  { to: "/agents", label: "Agent Activity", icon: Activity },
  { to: "/evidence", label: "Evidence & Sources", icon: BookOpenCheck },
  { to: "/settings", label: "Settings", icon: SettingsIcon },
];

function Dot({ on, label }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-xs text-slate-600" title={`${label}: ${on ? "connected" : "not connected"}`}>
      <span className={`h-2 w-2 rounded-full ${on ? "bg-emerald-500" : "bg-slate-300"}`} aria-hidden="true" />
      <span className="hidden md:inline">{label}</span>
      <span className="sr-only">{on ? "connected" : "not connected"}</span>
    </span>
  );
}

function Sidebar({ onNavigate }) {
  return (
    <nav aria-label="Main navigation" className="flex h-full flex-col gap-1 p-3">
      <div className="mb-4 flex items-center gap-2 px-2 py-2">
        <img src="/favicon.svg" alt="" className="h-8 w-8" />
        <div>
          <p className="text-sm font-semibold text-slate-900">KnowledgeOps AI</p>
          <p className="text-xs text-slate-500">Project intelligence</p>
        </div>
      </div>
      {NAV.map(({ to, label, icon: Icon, end }) => (
        <NavLink
          key={to}
          to={to}
          end={end}
          onClick={onNavigate}
          className={({ isActive }) =>
            `flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
              isActive ? "bg-brand-50 text-brand-700" : "text-slate-600 hover:bg-slate-100"
            }`
          }
        >
          <Icon size={18} aria-hidden="true" />
          {label}
        </NavLink>
      ))}
    </nav>
  );
}

export default function AppLayout() {
  const { integrations, syncing, startSync } = useApp();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const navigate = useNavigate();
  const { pathname } = useLocation();

  useEffect(() => setOpen(false), [pathname]);

  const submit = (e) => {
    e.preventDefault();
    const term = q.trim();
    if (term.length >= 2) navigate(`/knowledge?q=${encodeURIComponent(term)}`);
  };
  const connectedAny = integrations && (integrations.github?.connected || integrations.gmail?.connected);

  return (
    <div className="flex min-h-screen">
      {/* desktop sidebar */}
      <aside className="sticky top-0 hidden h-screen w-64 shrink-0 border-r border-slate-200 bg-white lg:block">
        <Sidebar />
      </aside>

      {/* mobile / tablet drawer */}
      {open && (
        <div className="fixed inset-0 z-40 lg:hidden">
          <div className="absolute inset-0 bg-slate-900/40" onClick={() => setOpen(false)} aria-hidden="true" />
          <aside className="absolute left-0 top-0 h-full w-72 max-w-[85%] bg-white shadow-xl">
            <button className="btn btn-secondary absolute right-2 top-2 !p-1.5" onClick={() => setOpen(false)} aria-label="Close menu">
              <X size={16} aria-hidden="true" />
            </button>
            <Sidebar onNavigate={() => setOpen(false)} />
          </aside>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex items-center gap-3 border-b border-slate-200 bg-white/95 px-4 py-3 backdrop-blur">
          <button className="btn btn-secondary !p-2 lg:hidden" onClick={() => setOpen(true)} aria-label="Open menu">
            <Menu size={18} aria-hidden="true" />
          </button>
          <form onSubmit={submit} role="search" className="relative max-w-xl flex-1">
            <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" aria-hidden="true" />
            <input
              className="input !pl-9"
              placeholder="Search the knowledge base…"
              aria-label="Search the knowledge base"
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
          </form>
          <div className="ml-auto flex items-center gap-3">
            <Dot on={Boolean(integrations?.github?.connected)} label="GitHub" />
            <Dot on={Boolean(integrations?.gmail?.connected)} label="Gmail" />
            <button
              className="btn btn-primary"
              disabled={syncing || !connectedAny}
              onClick={() => startSync({})}
              title={connectedAny ? "Fetch the latest GitHub and Gmail data into the knowledge base" : "Connect GitHub or Gmail in Settings first"}
            >
              {syncing ? <Loader2 size={16} className="animate-spin" aria-hidden="true" /> : <RefreshCw size={16} aria-hidden="true" />}
              <span className="hidden sm:inline">{syncing ? "Syncing…" : "Sync"}</span>
            </button>
          </div>
        </header>
        <main className="mx-auto w-full max-w-7xl flex-1 p-4 sm:p-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
