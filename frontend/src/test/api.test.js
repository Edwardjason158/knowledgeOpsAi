import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, request } from "../services/api";

const json = (body, status = 200) => ({ ok: status < 400, status, json: async () => body });

afterEach(() => vi.restoreAllMocks());

describe("API client", () => {
  it("builds query strings, skips empty values and parses JSON", async () => {
    const f = vi.spyOn(globalThis, "fetch").mockResolvedValue(json({ items: [1] }));
    const data = await api.commits({ repo: "a/b", since: "", limit: 5 });
    expect(data).toEqual({ items: [1] });
    expect(f.mock.calls[0][0]).toBe("/api/github/commits?repo=a%2Fb&limit=5");
    expect(f.mock.calls[0][1].method).toBe("GET");
  });

  it("posts JSON bodies", async () => {
    const f = vi.spyOn(globalThis, "fetch").mockResolvedValue(json({ answer: "x" }));
    await api.chat("hello", "s1");
    const [url, init] = f.mock.calls[0];
    expect(url).toBe("/api/chat");
    expect(init.method).toBe("POST");
    expect(init.headers["Content-Type"]).toBe("application/json");
    expect(JSON.parse(init.body)).toEqual({ message: "hello", session_id: "s1" });
  });

  it("turns backend error envelopes into ApiError with a readable message", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(json({ error: { code: "auth_failed", message: "GitHub rejected the access token", details: {} } }, 401));
    await expect(api.connectGithub("ghp_x")).rejects.toMatchObject({ name: "ApiError", status: 401, code: "auth_failed", message: "GitHub rejected the access token" });
  });

  it("reports validation errors and unknown failures", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(json({ detail: "Not found" }, 404));
    await expect(request("/api/x")).rejects.toThrow("Not found");
    vi.spyOn(globalThis, "fetch").mockResolvedValue({ ok: false, status: 502, json: async () => { throw new Error("bad json"); } });
    await expect(request("/api/x")).rejects.toThrow("Request failed (502)");
  });

  it("maps network failures to a friendly message", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"));
    const err = await request("/api/health").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.code).toBe("network_error");
    expect(err.message).toMatch(/Cannot reach the KnowledgeOps backend/);
  });

  it("uses the DELETE verb for disconnect and exposes every documented endpoint", async () => {
    const f = vi.spyOn(globalThis, "fetch").mockResolvedValue(json({}));
    await api.disconnect("gmail");
    expect(f.mock.calls[0][0]).toBe("/api/auth/gmail");
    expect(f.mock.calls[0][1].method).toBe("DELETE");
    for (const name of ["authStatus", "connectGithub", "connectGmail", "repositories", "commits", "issues", "pullRequests", "threads", "messages",
      "gmailSummary", "sync", "knowledgeStatus", "search", "chat", "chatHistory", "overview", "activity", "agentStatus", "agentActivity"]) {
      expect(typeof api[name]).toBe("function");
    }
  });
});
