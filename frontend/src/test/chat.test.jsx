import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("../services/api", async (importOriginal) => {
  const actual = await importOriginal();
  return { ...actual, api: {} };
});
import { api } from "../services/api";
import { chatAnswer, makeApi } from "./mockApi";
import { renderApp } from "./renderApp";

beforeEach(() => {
  Object.keys(api).forEach((k) => delete api[k]);
  Object.assign(api, makeApi());
});

describe("AI assistant chat", () => {
  it("offers the suggested questions and sends one when clicked", async () => {
    const user = userEvent.setup();
    renderApp("/assistant");
    const q = await screen.findByRole("button", { name: "What are the unresolved issues?" });
    expect(screen.getAllByRole("button").filter((b) => /\?|\.$/.test(b.textContent)).length).toBeGreaterThanOrEqual(10);
    await user.click(q);
    await waitFor(() => expect(api.chat).toHaveBeenCalledWith("What are the unresolved issues?", null));
    expect(await screen.findByTestId("msg-assistant")).toBeInTheDocument();
  });

  it("sends a typed message, shows a loading indicator, then the answer with citations and evidence", async () => {
    const user = userEvent.setup();
    let resolve;
    api.chat.mockReturnValue(new Promise((r) => { resolve = r; }));
    renderApp("/assistant");
    await user.type(await screen.findByLabelText("Message"), "Are there emails about issue 12?");
    await user.click(screen.getByRole("button", { name: /send/i }));

    expect(screen.getByTestId("msg-user")).toHaveTextContent("Are there emails about issue 12?");
    expect(screen.getByRole("status")).toHaveTextContent(/retrieving/i);
    expect(screen.getByLabelText("Message")).toHaveValue("");
    resolve(chatAnswer);

    const reply = await screen.findByTestId("msg-assistant");
    expect(reply).toHaveTextContent("Issue #12 is open and discussed in an email thread");
    expect(within(reply).getByTestId("citation-chip")).toHaveTextContent("E1");
    const cards = within(reply).getAllByTestId("source-card");
    expect(cards).toHaveLength(1); // only the cited source is shown up-front
    expect(cards[0]).toHaveTextContent("#12 Login crashes on null session");
    expect(cards[0]).toHaveTextContent("verified");
    expect(within(cards[0]).getByRole("link", { name: /open original/i })).toHaveAttribute("href", "https://github.com/acme/web/issues/12");
    await waitFor(() => expect(screen.queryByText(/retrieving/i)).not.toBeInTheDocument());

    // analysis details (findings + the remaining retrieved sources) are available on demand
    await user.click(within(reply).getByRole("button", { name: /show analysis details/i }));
    expect(within(reply).getByTestId("findings")).toHaveTextContent("Email thread relates to issue #12");
    expect(within(reply).getAllByTestId("source-card")).toHaveLength(2);
    expect(api.chat).toHaveBeenCalledWith("Are there emails about issue 12?", null);
  });

  it("keeps the session id for follow-up questions", async () => {
    const user = userEvent.setup();
    let n = 0;
    api.chat.mockImplementation(async () => ({ ...chatAnswer, message_id: `m${++n}`, run_id: `r${n}` }));
    renderApp("/assistant");
    await user.type(await screen.findByLabelText("Message"), "first");
    await user.click(screen.getByRole("button", { name: /send/i }));
    await screen.findByTestId("msg-assistant");
    await user.type(screen.getByLabelText("Message"), "second");
    await user.click(screen.getByRole("button", { name: /send/i }));
    await waitFor(() => expect(api.chat).toHaveBeenLastCalledWith("second", "s1"));
  });

  it("shows a clear error message when the request fails", async () => {
    const user = userEvent.setup();
    api.chat.mockRejectedValue(new Error("The language model service is unavailable."));
    renderApp("/assistant");
    await user.type(await screen.findByLabelText("Message"), "hello there");
    await user.click(screen.getByRole("button", { name: /send/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The language model service is unavailable.");
    expect(screen.getByRole("button", { name: /send/i })).toBeDisabled(); // input cleared, can retry
  });

  it("states when an answer has no supporting evidence", async () => {
    const user = userEvent.setup();
    api.chat.mockResolvedValue({ ...chatAnswer, answer: "No evidence found.", sources: [], findings: [], grounded: false,
      warnings: ["GitHub is not connected, so no GitHub evidence is available."] });
    renderApp("/assistant");
    await user.type(await screen.findByLabelText("Message"), "status?");
    await user.click(screen.getByRole("button", { name: /send/i }));
    const reply = await screen.findByTestId("msg-assistant");
    expect(reply).toHaveTextContent("could not be verified");
    expect(within(reply).getByTestId("warnings")).toHaveTextContent("GitHub is not connected");
  });

  it("restores saved history and can clear it", async () => {
    const user = userEvent.setup();
    api.chatHistory.mockResolvedValue({ session_id: "s9", messages: [
      { id: "1", role: "user", content: "earlier question" },
      { id: "2", role: "assistant", content: "earlier answer", sources: [], findings: [], warnings: [] },
    ] });
    renderApp("/assistant");
    expect(await screen.findByText("earlier question")).toBeInTheDocument();
    expect(screen.getByText("earlier answer")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /clear history/i }));
    await waitFor(() => expect(api.clearHistory).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryByText("earlier question")).not.toBeInTheDocument());
  });

  it("generates project summaries of each kind", async () => {
    const user = userEvent.setup();
    renderApp("/assistant");
    await user.click(await screen.findByRole("button", { name: "Weekly" }));
    await waitFor(() => expect(api.summarize).toHaveBeenCalledWith("weekly"));
    expect(await screen.findByText(/Weekly project summary \(last 7 days\)/)).toBeInTheDocument();
    for (const label of ["Daily", "Development", "Email", "Combined"]) {
      expect(screen.getByRole("button", { name: label })).toBeInTheDocument();
    }
  });
});
