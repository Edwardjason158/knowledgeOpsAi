// Thin client for the KnowledgeOps FastAPI backend. Secrets never live here: the optional
// VITE_API_TOKEN is only the app-level bearer token (API_AUTH_TOKEN) and GitHub/Google credentials stay server-side.
const BASE = import.meta.env.VITE_API_BASE_URL || "";
const TOKEN = import.meta.env.VITE_API_TOKEN || "";

export class ApiError extends Error {
  constructor(message, { status = 0, code = "error" } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

function qs(params = {}) {
  const p = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  });
  const s = p.toString();
  return s ? `?${s}` : "";
}

export async function request(path, { method = "GET", body, params, signal } = {}) {
  const headers = { Accept: "application/json" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (TOKEN) headers.Authorization = `Bearer ${TOKEN}`;
  let res;
  try {
    res = await fetch(`${BASE}${path}${qs(params)}`, {
      method,
      headers,
      signal,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch (err) {
    if (err?.name === "AbortError") throw err;
    throw new ApiError("Cannot reach the KnowledgeOps backend. Check that it is running.", { code: "network_error" });
  }
  let data = null;
  try {
    data = await res.json();
  } catch {
    /* empty or non-JSON body */
  }
  if (!res.ok) {
    const e = data?.error;
    const detail = typeof data?.detail === "string" ? data.detail : null;
    throw new ApiError(e?.message || detail || `Request failed (${res.status})`, {
      status: res.status,
      code: e?.code || "http_error",
    });
  }
  return data;
}

export const api = {
  health: () => request("/api/health"),
  // authentication
  authStatus: (verify = false) => request("/api/auth/status", { params: { verify: verify || undefined } }),
  connectGithub: (token) => request("/api/auth/github/connect", { method: "POST", body: { token } }),
  connectGmail: () => request("/api/auth/gmail/connect", { method: "POST" }),
  disconnect: (provider) => request(`/api/auth/${provider}`, { method: "DELETE" }),
  // GitHub
  repositories: () => request("/api/github/repositories"),
  commits: (params) => request("/api/github/commits", { params }),
  issues: (params) => request("/api/github/issues", { params }),
  pullRequests: (params) => request("/api/github/pull-requests", { params }),
  contributors: (params) => request("/api/github/contributors", { params }),
  // Gmail
  threads: (params) => request("/api/gmail/threads", { params }),
  messages: (params) => request("/api/gmail/messages", { params }),
  gmailSummary: (days) => request("/api/gmail/summary", { params: { days } }),
  // knowledge base
  sync: (body = {}) => request("/api/knowledge/sync", { method: "POST", body }),
  knowledgeStatus: () => request("/api/knowledge/status"),
  search: (params) => request("/api/knowledge/search", { params }),
  documents: (params) => request("/api/knowledge/documents", { params }),
  resetKnowledge: () => request("/api/knowledge/reset", { method: "POST" }),
  // assistant
  chat: (message, session_id) => request("/api/chat", { method: "POST", body: { message, session_id } }),
  chatHistory: (session_id) => request("/api/chat/history", { params: { session_id } }),
  clearHistory: () => request("/api/chat/history", { method: "DELETE" }),
  summarize: (kind, days) => request("/api/summaries", { method: "POST", body: { kind, days } }),
  evidence: (limit = 30) => request("/api/evidence", { params: { limit } }),
  // analytics + agents
  overview: () => request("/api/analytics/overview"),
  activity: (days = 30) => request("/api/analytics/activity", { params: { days } }),
  agentStatus: () => request("/api/agents/status"),
  agentActivity: (limit = 20) => request("/api/agents/activity", { params: { limit } }),
};
