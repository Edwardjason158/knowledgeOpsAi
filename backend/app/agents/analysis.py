"""Agent 3 - Analysis: derives findings (claims backed by quoted evidence) from retrieved + synced data:
unresolved work, email decisions, GitHub<->Gmail relationships, recent activity."""
from __future__ import annotations

import asyncio
import re
import time
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from app.agents.correlation import find_relationships
from app.agents.planner import Plan
from app.agents.state import AgentDeps, AgentState, EvidenceBook
from app.models.document import NormalizedDocument, parse_dt
from app.rag.retriever import evidence_from_doc

DECISION_RE = re.compile(
    r"\b(we(?:'ve| have)? decided|decision (?:is|was)|agreed (?:to|on|that)|we(?:'ll| will) go with|let's go with|"
    r"approved|going forward|confirmed that|the plan is|we(?:'re| are) going to|final(?:ly)? decided)\b", re.I)
HEADER_RE = re.compile(r"^(from|to|cc|date|subject):", re.I)
STALE_DAYS = 14


class Lookup:
    """Resolve doc_id -> document from the registry, falling back to documents fetched live through MCP."""

    def __init__(self, deps: AgentDeps, live: dict[str, dict[str, Any]]):
        self._db, self._live = deps.db, live

    def get(self, doc_id: str) -> NormalizedDocument | None:
        if doc_id in self._live:
            return NormalizedDocument(**self._live[doc_id])
        return self._db.get_document(doc_id)

    def live_docs(self, source: str, doc_types: list[str]) -> list[NormalizedDocument]:
        return [d for d in (NormalizedDocument(**v) for v in self._live.values())
                if d.source == source and d.doc_type in doc_types]


def _age_days(doc: NormalizedDocument, now: datetime) -> int | None:
    return (now - doc.timestamp).days if doc.timestamp else None


def _ev(doc: NormalizedDocument, quote: str) -> dict[str, str]:
    return {"doc_id": doc.doc_id, "quote": quote}


def _decision_sentences(doc: NormalizedDocument, limit: int = 2) -> list[str]:
    out: list[str] = []
    for piece in re.split(r"(?<=[.!?])\s+|\n+", doc.content):
        piece = piece.strip()
        if 20 <= len(piece) <= 300 and not HEADER_RE.match(piece) and DECISION_RE.search(piece):
            out.append(piece)
            if len(out) == limit:
                break
    return out


def _analyse(plan: Plan, evidence: list[dict[str, Any]], live: dict[str, dict], deps: AgentDeps) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    db, lookup = deps.db, Lookup(deps, live)
    since_ts = int(time.time()) - plan.since_days * 86400 if plan.since_days else None
    ev_docs = [d for d in (lookup.get(e["doc_id"]) for e in evidence) if d]
    findings: list[dict[str, Any]] = []

    def add(kind: str, claim: str, evid: list[dict[str, str]], confidence: str, **extra: Any) -> None:
        findings.append({"id": f"F{len(findings) + 1}", "kind": kind, "claim": claim, "evidence": evid,
                         "confidence": confidence, **extra})

    # corpus for open-work scan and correlation (registry first, live documents when nothing is synced)
    gh_types, repo = ["issue", "pull_request", "commit"], plan.repo
    gh_docs = (db.list_documents(source="github", doc_types=gh_types, repo=repo, limit=300)
               or lookup.live_docs("github", gh_types)) if "github" in plan.sources else []
    mail_docs = (db.list_documents(source="gmail", doc_types=["email_thread"], limit=150)
                 or lookup.live_docs("gmail", ["email_thread"])) if "gmail" in plan.sources else []
    seen = {d.doc_id for d in gh_docs + mail_docs}
    for d in ev_docs:
        if d.doc_id not in seen:
            (gh_docs if d.source == "github" else mail_docs).append(d)

    relationships = find_relationships(gh_docs, mail_docs) if plan.needs_correlation and gh_docs and mail_docs else []
    mailed_numbers: dict[str, list[str]] = {}
    for r in relationships:
        mailed_numbers.setdefault(r.github_doc_id, []).append(r.email_doc_id)

    # ---- unresolved issues / PRs needing attention ----
    open_items = [d for d in gh_docs if d.doc_type in ("issue", "pull_request") and d.state == "open"]
    if plan.needs_attention_scan or plan.intent in ("issues", "pull_requests", "summary", "cross_source", "overview"):
        open_items.sort(key=lambda d: d.timestamp or datetime.min.replace(tzinfo=timezone.utc))
        if open_items:
            add("stat", f"{len(open_items)} open issue/pull request item(s) in the synced data"
                f"{' for ' + plan.repo if plan.repo else ''}.",
                [_ev(d, "State: open") for d in open_items[:3]], "high", computed=True)
        for d in open_items[:8]:
            age = _age_days(d, now)
            flags = []
            if age is not None and age >= STALE_DAYS:
                flags.append(f"no activity for {age} days")
            if any(lbl.lower() in ("bug", "blocker", "critical", "urgent", "p0", "p1") for lbl in d.metadata.get("labels", [])):
                flags.append("priority/bug label")
            if not d.metadata.get("assignees") and d.doc_type == "issue":
                flags.append("unassigned")
            if d.doc_id in mailed_numbers:
                flags.append(f"discussed in {len(mailed_numbers[d.doc_id])} email thread(s)")
            add("unresolved_issue",
                f"\"{d.title}\" in {d.repo} is open" + (f" ({'; '.join(flags)})" if flags else "") + ".",
                [_ev(d, "State: open")], "high", needs_attention=bool(flags))

    # ---- decisions in emails ----
    if plan.needs_decisions or plan.intent in ("emails", "summary"):
        pool = [d for d in mail_docs if not since_ts or (d.ts >= since_ts)]
        pool.sort(key=lambda d: d.ts, reverse=True)
        count = 0
        for d in pool[:40]:
            for sentence in _decision_sentences(d):
                add("decision", f"Email thread \"{d.title}\" records: \"{sentence}\"", [_ev(d, sentence)], "medium",
                    basis="decision-language heuristic")
                count += 1
            if count >= 8:
                break

    # ---- GitHub <-> Gmail relationships ----
    shown = 0
    ev_ids = {d.doc_id for d in ev_docs}
    for r in relationships:
        if shown >= 8:
            break
        gh, mail = lookup.get(r.github_doc_id), lookup.get(r.email_doc_id)
        if not gh or not mail:
            continue
        if not plan.needs_correlation or not (plan.intent in ("cross_source", "summary", "overview")
                                                or r.github_doc_id in ev_ids or r.email_doc_id in ev_ids):
            continue
        state = f" ({gh.state})" if gh.state else ""
        add("relationship",
            f"Email thread \"{mail.title}\" relates to GitHub {gh.doc_type.replace('_', ' ')} \"{gh.title}\"{state} "
            f"[{r.level}]: {'; '.join(dict.fromkeys(r.reasons))}.",
            [_ev(mail, r.email_quote), _ev(gh, r.github_quote)],
            {"explicit": "high", "probable": "medium", "possible": "low"}[r.level],
            level=r.level, relationship={"github": gh.doc_id, "email": mail.doc_id, "reasons": r.reasons})
        shown += 1

    # ---- recent development activity ----
    commits = [d for d in gh_docs if d.doc_type == "commit" and (not since_ts or d.ts >= since_ts)]
    if commits and plan.intent in ("commits", "summary", "overview", "cross_source"):
        authors = Counter(d.metadata.get("author", "unknown") for d in commits)
        top = ", ".join(f"{a} ({n})" for a, n in authors.most_common(4))
        window = f"in the last {plan.since_days} days" if plan.since_days else "in the synced history"
        add("activity", f"{len(commits)} commit(s) {window}; contributors: {top}.",
            [_ev(d, d.content.splitlines()[0]) for d in sorted(commits, key=lambda x: x.ts, reverse=True)[:3]],
            "high", computed=True)
    threads = [d for d in mail_docs if not since_ts or d.ts >= since_ts]
    if threads and plan.intent in ("emails", "summary", "overview", "cross_source"):
        latest = max(threads, key=lambda d: d.ts)
        msgs = sum(int(d.metadata.get("message_count", 1)) for d in threads)
        add("activity", f"{len(threads)} email thread(s) with {msgs} message(s) in scope; the most recent is "
            f"\"{latest.title}\".", [_ev(latest, f"Subject: {latest.title}")], "high", computed=True)

    return {"findings": findings, "relationships": [r.__dict__ for r in relationships[:20]],
            "stats": {"github_docs_scanned": len(gh_docs), "email_threads_scanned": len(mail_docs),
                      "open_items": len(open_items), "relationships_found": len(relationships)}}


async def analysis_step(state: AgentState, deps: AgentDeps) -> tuple[dict, str, dict]:
    plan = Plan(**state["plan"])
    live = state.get("live_docs", {})
    result = await asyncio.to_thread(_analyse, plan, state.get("evidence", []), live, deps)

    # make sure every document cited by a finding is part of the evidence book, with a stable reference
    book, lookup = EvidenceBook(state.get("evidence", [])), Lookup(deps, live)
    for f in result["findings"]:
        for e in f["evidence"]:
            item = book.get(e["doc_id"])
            if item is None:
                doc = lookup.get(e["doc_id"])
                if doc:
                    item = book.add(evidence_from_doc(doc, origin="analysis", score=0.4))
            e["ref"] = item.ref if item else None
        f["refs"] = sorted({e["ref"] for e in f["evidence"] if e["ref"]}, key=lambda r: int(r[1:]))
    counts = Counter(f["kind"] for f in result["findings"])
    summary = f"{len(result['findings'])} finding(s): " + ", ".join(f"{k}={v}" for k, v in counts.items())
    return ({"analysis": result, "evidence": book.dump()}, summary,
            {"details": {"stats": result["stats"], "kinds": dict(counts)}})
