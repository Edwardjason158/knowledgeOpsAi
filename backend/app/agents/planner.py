"""Agent 1 - Planner: understands the question, picks sources, filters, identifiers and sub-tasks."""
from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, Field

from app.agents.llm import ask_llm
from app.agents.state import AgentDeps, AgentState
from app.core.errors import AppError

GITHUB_WORDS = ("commit", "repo", "repository", "branch", "pull request", "pull-request", "issue", "bug", "merge",
                "github", "contributor", "release")
MAIL_WORDS = ("email", "gmail", "mail", "inbox", "thread", "discussion", "conversation", "sender", "decision",
              "decided", "agreed")
CROSS_WORDS = ("related to", "relate", "correlat", "linked", "mention", "combined", "both", "across", "connection",
               "relationship", "corresponding")
ATTENTION_WORDS = ("attention", "unresolved", "open issue", "pending", "blocked", "overdue", "require", "outstanding",
                   "status", "stale", "need", "todo", "follow-up", "follow up")
DECISION_WORDS = ("decision", "decided", "agreed", "approved", "conclusion")
NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
                "ten": 10, "fourteen": 14, "thirty": 30}


class SubTask(BaseModel):
    id: str
    query: str
    sources: list[str]
    doc_types: list[str] | None = None
    goal: str = ""


class Plan(BaseModel):
    intent: str = "general"
    sources: list[str] = Field(default_factory=lambda: ["github", "gmail"])
    since_days: int | None = None
    states: list[str] | None = None
    identifiers: list[str] = Field(default_factory=list)
    repo: str | None = None
    tasks: list[SubTask] = Field(default_factory=list)
    needs_correlation: bool = False
    needs_attention_scan: bool = False
    needs_decisions: bool = False
    notes: list[str] = Field(default_factory=list)


def _has(text: str, words: tuple[str, ...]) -> bool:
    return any(w in text for w in words)


def _days(q: str) -> int | None:
    m = re.search(r"(?:last|past|previous)\s+(\d+|[a-z]+)\s+(day|week|month)s?", q)
    if m:
        raw = m.group(1)
        n = int(raw) if raw.isdigit() else NUMBER_WORDS.get(raw)
        if n:
            return n * {"day": 1, "week": 7, "month": 30}[m.group(2)]
    if "yesterday" in q:
        return 2
    if "today" in q or "daily" in q:
        return 1
    if re.search(r"\b(last|this|past)\s+week\b", q) or "weekly" in q:
        return 7
    if re.search(r"\b(last|this|past)\s+month\b", q):
        return 30
    return None


def heuristic_plan(question: str, overrides: dict[str, Any] | None = None, known_repos: list[str] | None = None) -> Plan:
    overrides = overrides or {}
    q = f" {question.lower()} "
    gh = _has(q, GITHUB_WORDS) or bool(re.search(r"\bprs?\b", q))
    mail = _has(q, MAIL_WORDS)
    cross = _has(q, CROSS_WORDS) or (gh and mail)
    sources = ["github", "gmail"] if (cross or not (gh or mail)) else (["github"] if gh else ["gmail"])

    github_types: list[str] | None = None
    if "commit" in q:
        github_types = ["commit"]
    elif "pull request" in q or "pull-request" in q or re.search(r"\bprs?\b", q):
        github_types = ["pull_request"]
    elif "issue" in q or "bug" in q:
        github_types = ["issue", "pull_request"] if re.search(r"unresolved|\bopen\b", q) else ["issue"]

    states: list[str] | None = None
    if re.search(r"unresolved|\bopen\b|pending|outstanding|unfinished|blocked|needs? attention|require", q):
        states = ["open"]
    elif re.search(r"\bclosed\b|resolved|\bfixed\b|merged", q):
        states = ["closed", "merged"]

    if github_types == ["commit"]:
        intent = "commits"
    elif github_types and "issue" in github_types:
        intent = "issues"
    elif github_types:
        intent = "pull_requests"
    elif sources == ["gmail"]:
        intent = "emails"
    else:
        intent = "overview"
    if cross and gh and mail:
        intent = "cross_source"
    if re.search(r"summar|digest|recap|weekly|daily", q) and intent in ("overview", "cross_source"):
        intent = "summary"

    identifiers = list(dict.fromkeys(re.findall(r"#\d+", question)))
    identifiers += [s for s in re.findall(r"\b[0-9a-f]{7,40}\b", question)
                    if re.search(r"\d", s) and re.search(r"[a-f]", s)]
    repo = next((r for r in (known_repos or []) if r.lower() in q), None)

    plan = Plan(
        intent=overrides.get("intent", intent), sources=overrides.get("sources", sources),
        since_days=overrides.get("since_days", _days(q)), states=states, identifiers=identifiers, repo=repo,
        needs_attention_scan=_has(q, ATTENTION_WORDS) or intent in ("summary", "cross_source"),
        needs_decisions=_has(q, DECISION_WORDS) or intent == "summary",
    )
    plan.needs_correlation = bool(overrides.get("correlate", len(plan.sources) == 2))
    for i, src in enumerate(plan.sources, 1):
        plan.tasks.append(SubTask(
            id=f"T{i}", query=question, sources=[src],
            doc_types=(github_types if src == "github" else ["email_thread"]) or None,
            goal=f"Find {'GitHub activity' if src == 'github' else 'email discussions'} relevant to the question",
        ))
    if plan.needs_correlation:
        plan.tasks.append(SubTask(id=f"T{len(plan.tasks) + 1}", query=question, sources=[],
                                  goal="Correlate GitHub items with email threads using identifiers and context"))
    if plan.since_days:
        plan.notes.append(f"Time window: last {plan.since_days} day(s)")
    return plan


async def refine_with_llm(plan: Plan, question: str, deps: AgentDeps) -> None:
    """Optional: let the LLM add focused retrieval sub-queries for complex, multi-part questions."""
    llm = deps.llm_factory()
    prompt = (
        "Split the user's project question into at most 3 focused search queries for a vector database that holds "
        "GitHub (commits, issues, pull requests, docs) and Gmail (email threads) content. "
        'Reply with ONLY JSON: {"queries":[{"query":"...","source":"github|gmail|both"}]}. '
        "If the question is already simple, return one query.\n\nQuestion: " + question
    )
    raw = await ask_llm(llm, [("user", prompt)], deps.settings.llm_timeout_seconds)
    data = json.loads(re.search(r"\{.*\}", raw, re.S).group(0))  # type: ignore[union-attr]
    existing = {t.query.lower() for t in plan.tasks}
    retrieval_tasks = [t for t in plan.tasks if t.sources]
    correlation_tasks = [t for t in plan.tasks if not t.sources]
    for q in data.get("queries", [])[:3]:
        text = str(q.get("query", "")).strip()
        if not text or text.lower() in existing:
            continue
        src = q.get("source", "both")
        sources = [src] if src in plan.sources else plan.sources
        retrieval_tasks.append(SubTask(id=f"T{len(retrieval_tasks) + 1}", query=text, sources=sources,
                                       goal="LLM-suggested sub-query"))
        existing.add(text.lower())
    plan.tasks = retrieval_tasks + correlation_tasks


async def planner_step(state: AgentState, deps: AgentDeps) -> tuple[dict, str, dict]:
    plan = heuristic_plan(state["question"], state.get("overrides"), deps.db.distinct_repos())
    if deps.settings.llm_configured and not state.get("overrides"):
        try:
            await refine_with_llm(plan, state["question"], deps)
            plan.notes.append("LLM added focused sub-queries")
        except (AppError, ValueError, AttributeError, json.JSONDecodeError) as exc:
            plan.notes.append(f"LLM planning skipped ({type(exc).__name__}); used rule-based plan")
    summary = (f"intent={plan.intent}; sources={','.join(plan.sources)}; tasks={len(plan.tasks)}; "
               f"window={plan.since_days or 'none'}d; correlate={plan.needs_correlation}")
    return {"plan": plan.model_dump()}, summary, {"details": {"plan": plan.model_dump()}}
