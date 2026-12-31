// Test doubles for the backend API (used ONLY by the frontend test-suite).
import { vi } from "vitest";

export const integrations = {
  github: { provider: "github", connected: true, auth_method: "Personal access token (read-only)", credential_source: "stored",
    account: { login: "dana" }, last_sync_at: new Date().toISOString(), last_error: null, sync_stats: { documents: 8 },
    data_sources: ["Repositories"], configured: true, needs_reauth: false },
  gmail: { provider: "gmail", connected: false, auth_method: "OAuth 2.0 (gmail.readonly)", credential_source: null,
    account: null, last_sync_at: null, last_error: null, sync_stats: null, data_sources: ["Email threads"], configured: true, needs_reauth: false },
};

export const overview = {
  has_data: true,
  totals: { repositories: 2, commits: 41, open_issues: 7, issues: 12, pull_requests: 5, open_pull_requests: 2, email_threads: 9, emails: 23 },
  recent_activity: [{ doc_id: "github:acme/web:issue:12", source: "github", doc_type: "issue", title: "#12 Login crashes on null session",
    timestamp: new Date().toISOString(), url: "https://github.com/acme/web/issues/12", repo: "acme/web", state: "open", author: "dana" }],
  recent_discussions: [{ doc_id: "gmail:thread:t1", source: "gmail", doc_type: "email_thread", title: "Hotfix plan for login crash",
    timestamp: new Date().toISOString(), url: "https://mail.google.com/x", senders: ["dana@acme.com"], message_count: 2 }],
  latest_updates: [],
  sync: { github: { last_success_at: new Date().toISOString(), last_error: null }, gmail: { last_success_at: null, last_error: null } },
};

export const activity = {
  days: 30,
  timeline: [{ date: "2026-01-01", commits: 1, issues: 0, pull_requests: 0, emails: 2 }],
  contributors: [{ name: "Dana Dev", commits: 5 }],
  issue_states: [{ state: "open", count: 7 }],
  pull_request_states: [{ state: "open", count: 2 }],
};

export const knowledge = {
  sync: { running: false, message: null, results: {} },
  sources: { github: { documents: 8, state: null }, gmail: { documents: 3, state: null } },
  by_type: { issue: 3, email_thread: 3 },
  vector_store: { ok: true, points: 12, mode: "embedded", collection: "knowledgeops" },
  embedding_model: "fastembed:BAAI/bge-small-en-v1.5", chunking: { size: 1200, overlap: 150 }, repositories: ["acme/web"],
};

export const chatAnswer = {
  session_id: "s1", run_id: "r1", message_id: "m1",
  answer: "Issue #12 is open and discussed in an email thread [E1].",
  sources: [
    { ref: "E1", doc_id: "github:acme/web:issue:12", source: "github", doc_type: "issue", title: "#12 Login crashes on null session",
      excerpt: "NullPointerException in auth middleware", timestamp: new Date().toISOString(), url: "https://github.com/acme/web/issues/12",
      verified: true, cited: true, metadata: {} },
    { ref: "E2", doc_id: "gmail:thread:t1", source: "gmail", doc_type: "email_thread", title: "Hotfix plan for login crash",
      excerpt: "Fixes #12", timestamp: new Date().toISOString(), url: "https://mail.google.com/x", verified: true, cited: false, metadata: {} },
  ],
  findings: [{ id: "F1", kind: "relationship", claim: "Email thread relates to issue #12", status: "verified", level: "explicit", refs: ["E1", "E2"], evidence: [], checks: [] }],
  warnings: [], conflicts: [], degraded: false, grounded: true,
};

export function makeApi(overrides = {}) {
  return {
    health: vi.fn().mockResolvedValue({ status: "ok", llm_configured: true, embedding_model: "x", vector_store: { ok: true } }),
    authStatus: vi.fn().mockResolvedValue(integrations),
    connectGithub: vi.fn().mockResolvedValue({ connected: true }),
    connectGmail: vi.fn().mockResolvedValue({ authorization_url: "https://accounts.google.com/o/oauth2/v2/auth?x=1" }),
    disconnect: vi.fn().mockResolvedValue({ connected: false, documents_removed: 3 }),
    repositories: vi.fn().mockResolvedValue({ items: [{ full_name: "acme/web", description: "Customer web app", url: "https://github.com/acme/web",
      language: "Python", stars: 3, default_branch: "main", open_issues_count: 3, synced: true }] }),
    commits: vi.fn().mockResolvedValue({ items: [] }),
    issues: vi.fn().mockResolvedValue({ items: [] }),
    pullRequests: vi.fn().mockResolvedValue({ items: [] }),
    contributors: vi.fn().mockResolvedValue({ items: [] }),
    threads: vi.fn().mockResolvedValue({ items: [] }),
    messages: vi.fn().mockResolvedValue({ items: [] }),
    gmailSummary: vi.fn().mockResolvedValue({}),
    sync: vi.fn().mockResolvedValue({ started: true }),
    knowledgeStatus: vi.fn().mockResolvedValue(knowledge),
    search: vi.fn().mockResolvedValue({ items: [], count: 0 }),
    documents: vi.fn().mockResolvedValue({ total: 0, items: [] }),
    resetKnowledge: vi.fn().mockResolvedValue({ reset: true }),
    chat: vi.fn().mockResolvedValue(chatAnswer),
    chatHistory: vi.fn().mockResolvedValue({ session_id: null, messages: [] }),
    clearHistory: vi.fn().mockResolvedValue({ cleared: true }),
    summarize: vi.fn().mockResolvedValue({ ...chatAnswer, kind: "weekly", title: "Weekly project summary", days: 7 }),
    evidence: vi.fn().mockResolvedValue({ items: [] }),
    overview: vi.fn().mockResolvedValue(overview),
    activity: vi.fn().mockResolvedValue(activity),
    agentStatus: vi.fn().mockResolvedValue({ llm: { configured: true, model: "m" }, agents: [] }),
    agentActivity: vi.fn().mockResolvedValue({ items: [] }),
    ...overrides,
  };
}
