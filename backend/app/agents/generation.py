"""Response generation: the LLM answers strictly from verified evidence and cites it as [E#]."""
from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from app.agents.llm import ask_llm
from app.agents.planner import Plan
from app.agents.state import AgentDeps, AgentState, EvidenceBook
from app.core.errors import ConfigurationError, LLMError

SYSTEM_PROMPT = """You are KnowledgeOps AI, a project-intelligence assistant that answers questions about a team's GitHub \
repositories and Gmail project emails.

STRICT RULES
1. Answer ONLY from the CONTEXT below (evidence items labelled [E#] and analysis findings labelled F#). Never use outside \
knowledge about the project and never invent issue numbers, commit hashes, people, dates or numbers.
2. After every factual statement add its supporting evidence reference(s) like [E3] or [E1, E4]. Only use references that exist.
3. If the context does not support something the user asked, say plainly that it could not be verified from the available data.
4. GitHub <-> Gmail relationships: state the confidence level (explicit / probable / possible) and the basis given in the \
finding. Do not call two items related unless a finding says so.
5. Findings marked UNVERIFIED must not be stated as fact. Mention CONFLICTS and important WARNINGS briefly.
6. Be concise: short sections or bullets in Markdown, dates as YYYY-MM-DD. Do not repeat the context verbatim."""

MAX_PROMPT_ITEMS = 16
ITEM_CHARS = 550


def build_context(state: AgentState, book: EvidenceBook) -> str:
    verification = state.get("verification") or {}
    status = {r["id"]: r["status"] for r in verification.get("findings", [])}
    findings = state.get("analysis", {}).get("findings", [])
    needed = {r for f in findings for r in f.get("refs", [])}
    items = [i for n, i in enumerate(book.items) if n < MAX_PROMPT_ITEMS or i.ref in needed]

    ev_lines = []
    for i in items:
        meta = ", ".join(f"{k}={v}" for k, v in i.metadata.items() if k in ("repo", "state", "author", "number", "labels"))
        flag = "" if i.verified is not False else " (UNVERIFIED excerpt)"
        ev_lines.append(f"[{i.ref}] {i.source}/{i.doc_type} | {i.title} | {(i.timestamp or 'n/a')[:10]} | {meta} | "
                        f"{i.url or 'no url'}{flag}\n    {i.excerpt[:ITEM_CHARS]}")
    f_lines = []
    for f in findings:
        st = status.get(f["id"], "unchecked")
        tag = "VERIFIED" if st == "verified" else "PARTIALLY VERIFIED" if st == "partial" else "UNVERIFIED"
        f_lines.append(f"{f['id']} [{tag}] ({f['kind']}, confidence {f['confidence']}) {f['claim']} "
                       f"evidence: {', '.join(f.get('refs', [])) or 'none'}")
    parts = ["EVIDENCE:\n" + ("\n".join(ev_lines) or "(none)"), "FINDINGS:\n" + ("\n".join(f_lines) or "(none)")]
    if verification.get("conflicts"):
        parts.append("CONFLICTS:\n" + "\n".join(f"- {c['detail']}" for c in verification["conflicts"]))
    warnings = [*state.get("warnings", []), *verification.get("warnings", [])]
    if warnings:
        parts.append("WARNINGS:\n" + "\n".join(f"- {w}" for w in dict.fromkeys(warnings)))
    return "\n\n".join(parts)


def no_evidence_answer(state: AgentState) -> str:
    reasons = list(dict.fromkeys(state.get("warnings", [])))
    text = ("I could not find any GitHub or Gmail information relevant to this question, so I cannot answer it "
            "from the available data.")
    if reasons:
        text += "\n\n" + "\n".join(f"- {r}" for r in reasons)
    else:
        text += ("\n\n- Connect GitHub/Gmail in **Settings** and run a sync from the **Knowledge Base** page, "
                 "or rephrase the question.")
    return text


def extractive_answer(state: AgentState, book: EvidenceBook, reason: str) -> str:
    """Used only when the LLM is unavailable: lists the verified findings/evidence without any generated prose."""
    status = {r["id"]: r["status"] for r in (state.get("verification") or {}).get("findings", [])}
    lines = [f"**The language model is unavailable ({reason}).** Showing verified findings extracted directly from "
             "your GitHub/Gmail data instead of a generated answer.\n"]
    shown = 0
    for f in state.get("analysis", {}).get("findings", []):
        if status.get(f["id"]) in ("verified", "partial"):
            lines.append(f"- {f['claim']} {' '.join(f'[{r}]' for r in f.get('refs', []))}")
            shown += 1
    if not shown:
        lines.append("Most relevant retrieved items:")
        for i in book.items[:8]:
            lines.append(f"- {i.title} ({i.source}/{i.doc_type}, {(i.timestamp or 'n/a')[:10]}) [{i.ref}]")
    return "\n".join(lines)


async def generation_step(state: AgentState, deps: AgentDeps) -> tuple[dict, str, dict]:
    book = EvidenceBook(state.get("evidence", []))
    if not book.items:
        return {"answer": no_evidence_answer(state), "llm_error": None}, "no evidence; skipped LLM", {"details": {"llm": False}}

    attempts = state.get("workflow", {}).get("attempts", {}).get("generation", 0)
    max_attempts = deps.settings.agent_max_retries + 1
    plan = Plan(**state["plan"])
    history = [HumanMessage(m["content"]) if m["role"] == "user" else AIMessage(m["content"])
               for m in state.get("history", [])[-6:]]
    messages = [SystemMessage(SYSTEM_PROMPT), *history, HumanMessage(
        f"QUESTION: {state['question']}\n\nPLAN: intent={plan.intent}; sources={', '.join(plan.sources)}; "
        f"window={plan.since_days or 'unspecified'} days\n\nCONTEXT\n{build_context(state, book)}\n\n"
        "Write the answer now. Remember to cite [E#] after each factual statement.")]
    try:
        llm = deps.llm_factory()
        text = await ask_llm(llm, messages, deps.settings.llm_timeout_seconds)
    except ConfigurationError as exc:
        reason = exc.message
    except LLMError as exc:
        if exc.code != "llm_auth_failed" and attempts + 1 < max_attempts:
            raise  # transient: let the workflow agent retry
        reason = exc.message
    else:
        return {"answer": text.strip(), "llm_error": None}, f"answer generated ({len(text)} chars)", {
            "details": {"llm": True, "model": deps.settings.llm_model, "evidence_in_prompt": len(book.items)}}
    return ({"answer": extractive_answer(state, book, reason), "llm_error": reason},
            f"LLM unavailable ({reason}); extractive answer", {"details": {"llm": False, "error": reason}})
