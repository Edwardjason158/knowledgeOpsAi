import { useCallback, useEffect, useRef, useState } from "react";
import { Loader2, Send, Sparkles, Trash2 } from "lucide-react";
import { api } from "../services/api";
import { ChatMessage } from "../components/ChatMessage";
import { Card, ErrorBanner, PageHeader } from "../components/ui";
import { useApp } from "../context/AppContext";

export const SUGGESTED = [
  "What is the current status of my project?",
  "Summarise recent GitHub commits.",
  "What are the unresolved issues?",
  "Summarise the latest project discussions from Gmail.",
  "What important decisions were made in recent emails?",
  "Are there any emails related to the open GitHub issues?",
  "What are the major activities completed recently?",
  "Which tasks appear to require attention?",
  "Give me a combined summary of GitHub and Gmail project activities.",
  "What are the important project updates from the last seven days?",
];

const SUMMARIES = [
  { kind: "daily", label: "Daily" },
  { kind: "weekly", label: "Weekly" },
  { kind: "development", label: "Development" },
  { kind: "email", label: "Email" },
  { kind: "combined", label: "Combined" },
];

export default function Assistant() {
  const { integrations } = useApp();
  const [messages, setMessages] = useState([]);
  const [sessionId, setSessionId] = useState(null);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(null); // label of the running request
  const [error, setError] = useState(null);
  const [loadingHistory, setLoadingHistory] = useState(true);
  const endRef = useRef(null);

  useEffect(() => {
    let alive = true;
    api
      .chatHistory()
      .then((h) => {
        if (!alive) return;
        setSessionId(h.session_id);
        setMessages(h.messages);
      })
      .catch((e) => alive && setError(e))
      .finally(() => alive && setLoadingHistory(false));
    return () => {
      alive = false;
    };
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView?.({ behavior: "smooth", block: "end" });
  }, [messages, busy]);

  const ask = useCallback(
    async (text) => {
      const q = text.trim();
      if (!q || busy) return;
      setError(null);
      setInput("");
      setMessages((m) => [...m, { id: `u${Date.now()}`, role: "user", content: q }]);
      setBusy("Planning, retrieving and verifying evidence…");
      try {
        const r = await api.chat(q, sessionId);
        setSessionId(r.session_id);
        setMessages((m) => [...m, { id: r.message_id || r.run_id, role: "assistant", content: r.answer, ...r }]);
      } catch (e) {
        setError(e);
      } finally {
        setBusy(null);
      }
    },
    [busy, sessionId],
  );

  const summarize = async ({ kind, label }) => {
    if (busy) return;
    setError(null);
    setMessages((m) => [...m, { id: `u${Date.now()}`, role: "user", content: `Generate a ${label.toLowerCase()} summary` }]);
    setBusy(`Generating ${label.toLowerCase()} summary…`);
    try {
      const r = await api.summarize(kind);
      setMessages((m) => [...m, { id: r.run_id, role: "assistant", content: `${r.title} (last ${r.days} days)\n\n${r.answer}`, ...r }]);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  };

  const clear = async () => {
    try {
      await api.clearHistory();
      setMessages([]);
      setSessionId(null);
    } catch (e) {
      setError(e);
    }
  };

  const anyConnected = integrations?.github?.connected || integrations?.gmail?.connected;

  return (
    <>
      <PageHeader title="AI Assistant" subtitle="Ask about your GitHub and Gmail project data. Answers are grounded in retrieved evidence.">
        <button className="btn btn-secondary" onClick={clear} disabled={!messages.length || Boolean(busy)}>
          <Trash2 size={14} aria-hidden="true" /> Clear history
        </button>
      </PageHeader>

      <div className="flex flex-col gap-4">
        <Card title="Generate a project summary">
          <div className="flex flex-wrap gap-2">
            {SUMMARIES.map((s) => (
              <button key={s.kind} className="btn btn-secondary" disabled={Boolean(busy)} onClick={() => summarize(s)}>
                <Sparkles size={14} aria-hidden="true" /> {s.label}
              </button>
            ))}
          </div>
        </Card>

        <div className="card min-h-[320px] space-y-5 p-4" aria-live="polite" data-testid="chat-log">
          {loadingHistory && <p className="text-sm text-slate-500">Loading conversation…</p>}
          {!loadingHistory && !messages.length && (
            <div>
              <p className="text-sm font-medium text-slate-700">Try one of these questions</p>
              {!anyConnected && (
                <p className="mt-1 text-xs text-amber-700">Nothing is connected yet, so answers will report that no evidence is available. Connect sources in Settings.</p>
              )}
              <div className="mt-3 flex flex-wrap gap-2">
                {SUGGESTED.map((q) => (
                  <button key={q} className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1.5 text-left text-xs text-slate-700 hover:border-brand-500 hover:bg-brand-50" onClick={() => ask(q)}>
                    {q}
                  </button>
                ))}
              </div>
            </div>
          )}
          {messages.map((m) => (
            <ChatMessage key={m.id} message={m} />
          ))}
          {busy && (
            <div className="flex items-center gap-2 text-sm text-slate-500" role="status">
              <Loader2 size={16} className="animate-spin" aria-hidden="true" /> {busy}
            </div>
          )}
          <div ref={endRef} />
        </div>

        <ErrorBanner error={error} />

        <form
          className="sticky bottom-2 flex gap-2 rounded-xl border border-slate-200 bg-white p-2 shadow-md"
          onSubmit={(e) => {
            e.preventDefault();
            ask(input);
          }}
        >
          <input
            className="input border-0 focus:ring-0"
            placeholder="Ask about commits, issues, pull requests or email discussions…"
            aria-label="Message"
            value={input}
            maxLength={2000}
            onChange={(e) => setInput(e.target.value)}
          />
          <button className="btn btn-primary" type="submit" disabled={!input.trim() || Boolean(busy)}>
            <Send size={16} aria-hidden="true" /> <span className="hidden sm:inline">Send</span>
          </button>
        </form>
      </div>
    </>
  );
}
