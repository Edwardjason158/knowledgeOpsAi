import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("../services/api", async (importOriginal) => {
  const actual = await importOriginal();
  return { ...actual, api: {} };
});
import { api } from "../services/api";
import { makeApi, overview, integrations } from "./mockApi";
import { renderApp } from "./renderApp";

beforeEach(() => {
  Object.keys(api).forEach((k) => delete api[k]);
  Object.assign(api, makeApi());
});

describe("dashboard rendering", () => {
  it("shows statistics that come from the API", async () => {
    renderApp("/");
    expect(await screen.findByRole("heading", { name: "Overview" })).toBeInTheDocument();
    const cards = await screen.findAllByTestId("stat-card");
    expect(cards).toHaveLength(6);
    const text = cards.map((c) => c.textContent).join(" | ");
    expect(text).toMatch(/Repositories\s*2/);
    expect(text).toMatch(/Commits\s*41/);
    expect(text).toMatch(/Open issues\s*7/);
    expect(text).toMatch(/Pull requests\s*5/);
    expect(text).toMatch(/Emails processed\s*23/);
    expect(await screen.findByText("#12 Login crashes on null session")).toBeInTheDocument();
    expect(screen.getByText("Hotfix plan for login crash")).toBeInTheDocument();
    expect(api.overview).toHaveBeenCalled();
    expect(api.activity).toHaveBeenCalled();
  });

  it("shows an empty state instead of invented numbers when nothing is synced", async () => {
    api.overview.mockResolvedValue({ ...overview, has_data: false, recent_activity: [], recent_discussions: [], latest_updates: [],
      totals: Object.fromEntries(Object.keys(overview.totals).map((k) => [k, 0])) });
    renderApp("/");
    expect(await screen.findByText("No data has been synchronised yet")).toBeInTheDocument();
  });

  it("shows a readable error when the backend is unreachable", async () => {
    api.overview.mockRejectedValue(new Error("Cannot reach the KnowledgeOps backend. Check that it is running."));
    renderApp("/");
    expect(await screen.findByRole("alert")).toHaveTextContent("Cannot reach the KnowledgeOps backend");
  });
});

describe("navigation", () => {
  it("lists all eight sections and navigates between pages", async () => {
    const user = userEvent.setup();
    renderApp("/");
    const nav = screen.getAllByRole("navigation", { name: "Main navigation" })[0];
    const labels = within(nav).getAllByRole("link").map((a) => a.textContent);
    expect(labels).toEqual(["Overview", "AI Assistant", "GitHub Intelligence", "Gmail Intelligence", "Knowledge Base", "Agent Activity", "Evidence & Sources", "Settings"]);

    const pages = [["AI Assistant", "AI Assistant"], ["GitHub Intelligence", "GitHub Intelligence"], ["Gmail Intelligence", "Gmail Intelligence"],
      ["Knowledge Base", "Knowledge Base"], ["Agent Activity", "Agent Activity"], ["Evidence & Sources", "Evidence & Sources"], ["Settings", "Settings"]];
    for (const [link, heading] of pages) {
      await user.click(within(nav).getByRole("link", { name: link }));
      expect(await screen.findByRole("heading", { level: 1, name: heading })).toBeInTheDocument();
    }
  });

  it("top-bar search opens the knowledge base and runs a semantic search", async () => {
    const user = userEvent.setup();
    api.search.mockResolvedValue({ count: 1, items: [{ ref: "S1", doc_id: "d1", source: "github", doc_type: "issue", title: "Login bug", excerpt: "x", score: 0.8, url: "https://github.com/a/b/issues/1", timestamp: null }] });
    renderApp("/");
    await user.type(screen.getByRole("textbox", { name: "Search the knowledge base" }), "login crash{enter}");
    expect(await screen.findByRole("heading", { level: 1, name: "Knowledge Base" })).toBeInTheDocument();
    await waitFor(() => expect(api.search).toHaveBeenCalledWith(expect.objectContaining({ q: "login crash" })));
    expect(await screen.findByText("Login bug")).toBeInTheDocument();
  });

  it("the Sync button starts a synchronisation", async () => {
    const user = userEvent.setup();
    renderApp("/");
    const btn = await screen.findByRole("button", { name: /sync/i });
    await waitFor(() => expect(btn).toBeEnabled());
    await user.click(btn);
    await waitFor(() => expect(api.sync).toHaveBeenCalledWith({}));
  });
});

describe("responsive layout", () => {
  it("keeps the desktop sidebar for large screens and offers a drawer menu on small screens", async () => {
    const user = userEvent.setup();
    const { container } = renderApp("/");
    expect(container.querySelector("aside")).toHaveClass("hidden", "lg:block");
    const menu = screen.getByRole("button", { name: "Open menu" });
    expect(menu).toHaveClass("lg:hidden");
    expect(screen.getAllByRole("navigation", { name: "Main navigation" })).toHaveLength(1);
    await user.click(menu);
    const navs = screen.getAllByRole("navigation", { name: "Main navigation" });
    expect(navs).toHaveLength(2);
    await user.click(within(navs[1]).getByRole("link", { name: "Settings" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Settings" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByRole("navigation", { name: "Main navigation" })).toHaveLength(1));
  });

  it("uses responsive grid classes for the stat cards", async () => {
    renderApp("/");
    const [card] = await screen.findAllByTestId("stat-card");
    expect(card.parentElement.className).toMatch(/grid-cols-2/);
    expect(card.parentElement.className).toMatch(/md:grid-cols-3/);
    expect(card.parentElement.className).toMatch(/xl:grid-cols-6/);
  });
});

describe("settings / integrations", () => {
  it("shows connection status and connects GitHub with a token", async () => {
    const user = userEvent.setup();
    api.authStatus.mockResolvedValue({ ...integrations, github: { ...integrations.github, connected: false, account: null } });
    renderApp("/settings");
    const input = await screen.findByLabelText("Personal access token");
    const connect = screen.getByRole("button", { name: /connect github/i });
    expect(connect).toBeDisabled();
    await user.type(input, "ghp_" + "a".repeat(36));
    api.authStatus.mockResolvedValue(integrations);
    await user.click(connect);
    await waitFor(() => expect(api.connectGithub).toHaveBeenCalledWith("ghp_" + "a".repeat(36)));
    expect(await screen.findByText("GitHub connected (read-only).")).toBeInTheDocument();
    expect(screen.getByText("dana")).toBeInTheDocument();
  });

  it("starts the Gmail OAuth flow by redirecting to Google", async () => {
    const user = userEvent.setup();
    const assign = vi.fn();
    Object.defineProperty(window, "location", { value: { ...window.location, assign }, writable: true });
    renderApp("/settings");
    await user.click(await screen.findByRole("button", { name: /connect gmail/i }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith(expect.stringContaining("accounts.google.com")));
  });

  it("explains missing Google configuration instead of pretending to connect", async () => {
    api.authStatus.mockResolvedValue({ ...integrations, gmail: { ...integrations.gmail, configured: false } });
    renderApp("/settings");
    expect(await screen.findByText(/Gmail is not configured on the server/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /connect gmail/i })).toBeDisabled();
  });

  it("disconnects and reports how much stored data was removed", async () => {
    const user = userEvent.setup();
    renderApp("/settings");
    await user.click(await screen.findByRole("button", { name: /^disconnect$/i }));
    await waitFor(() => expect(api.disconnect).toHaveBeenCalledWith("github"));
    expect(await screen.findByText(/3 stored document\(s\) removed/)).toBeInTheDocument();
  });

  it("surfaces backend errors from connect attempts", async () => {
    const user = userEvent.setup();
    api.authStatus.mockResolvedValue({ ...integrations, github: { ...integrations.github, connected: false, account: null } });
    api.connectGithub.mockRejectedValue(new Error("GitHub rejected the access token"));
    renderApp("/settings");
    await user.type(await screen.findByLabelText("Personal access token"), "ghp_" + "b".repeat(36));
    await user.click(screen.getByRole("button", { name: /connect github/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("GitHub rejected the access token");
  });
});

describe("GitHub and Gmail pages", () => {
  it("lists repositories and applies the status filter to issues", async () => {
    const user = userEvent.setup();
    api.issues.mockResolvedValue({ items: [{ number: 12, title: "Login crashes", state: "open", repo: "acme/web", author: "dana", labels: ["bug"], comments: 1,
      assignees: [], created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-02T00:00:00Z", url: "https://github.com/acme/web/issues/12" }] });
    renderApp("/github");
    expect(await screen.findByText("acme/web")).toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Issues" }));
    expect(await screen.findByText(/#12 Login crashes/)).toBeInTheDocument();
    await user.selectOptions(screen.getByRole("combobox", { name: "Status" }), "open");
    await waitFor(() => expect(api.issues).toHaveBeenLastCalledWith(expect.objectContaining({ state: "open" })));
  });

  it("searches Gmail threads and requests a decision summary", async () => {
    const user = userEvent.setup();
    api.authStatus.mockResolvedValue({ ...integrations, gmail: { ...integrations.gmail, connected: true } });
    api.threads.mockResolvedValue({ items: [{ id: "t1", subject: "Hotfix plan", message_count: 2, participants: ["dana@acme.com"],
      first_date: "2026-01-01T00:00:00Z", last_date: "2026-01-02T00:00:00Z", preview: "We decided to ship", url: "https://mail.google.com/x" }] });
    api.gmailSummary.mockResolvedValue({ answer: "Decision recorded [E1].", days: 30, warnings: [], conflicts: [], sources: [],
      findings: [{ id: "F1", kind: "decision", claim: "Ship the hotfix Friday", status: "verified", refs: ["E1"] }] });
    renderApp("/gmail");
    expect(await screen.findByText("Hotfix plan")).toBeInTheDocument();
    await user.type(screen.getByRole("textbox", { name: "Search emails" }), "hotfix{enter}");
    await waitFor(() => expect(api.threads).toHaveBeenLastCalledWith(expect.objectContaining({ q: "hotfix newer_than:30d" })));
    await user.click(screen.getByRole("button", { name: /summarise discussions/i }));
    expect(await screen.findByText("Ship the hotfix Friday")).toBeInTheDocument();
  });
});
