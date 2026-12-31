"""Agent 2 - Retrieval: Qdrant semantic search (+ metadata filters), exact identifier lookup, recency listing,
and live access to GitHub / Gmail through MCP when nothing has been synced yet."""
from __future__ import annotations

import asyncio
import time
from typing import Any

from app.agents.planner import Plan
from app.agents.state import AgentDeps, AgentState, EvidenceBook
from app.core.errors import (AppError, EmbeddingError, IntegrationAuthError, NotConnectedError, PermissionDeniedError,
                             RateLimitError, VectorStoreError)
from app.integrations.github.normalizer import normalize_repository_bundle
from app.integrations.gmail.normalizer import normalize_threads
from app.models.document import NormalizedDocument
from app.models.evidence import EvidenceItem
from app.rag.retriever import evidence_from_doc
from app.vector_store.qdrant_store import SearchFilter

PER_SOURCE_LIMIT = 12
LIST_INTENTS = {"commits", "issues", "pull_requests", "emails", "summary", "overview", "cross_source"}
NON_RETRYABLE = (IntegrationAuthError, PermissionDeniedError, RateLimitError, NotConnectedError)
LABEL = {"github": "GitHub", "gmail": "Gmail"}


def _filter(plan: Plan, source: str, doc_types: list[str] | None, relax: bool) -> SearchFilter:
    flt = SearchFilter(source=source, doc_types=doc_types)
    if source == "github" and plan.repo:
        flt.repo = plan.repo
    if plan.since_days and not relax:
        flt.since_ts = int(time.time()) - plan.since_days * 86400
    if (plan.states and not relax and source == "github" and doc_types
            and set(doc_types) <= {"issue", "pull_request"}):
        flt.states = plan.states
    return flt


def _search_indexed(deps: AgentDeps, plan: Plan, source: str, relax: bool) -> tuple[dict[str, EvidenceItem], list[str]]:
    found: dict[str, EvidenceItem] = {}
    warnings: list[str] = []

    def keep(item: EvidenceItem) -> None:
        cur = found.get(item.doc_id)
        if cur is None or item.score > cur.score:
            found[item.doc_id] = item

    tasks = [t for t in plan.tasks if source in t.sources]
    for task in tasks:
        flt = _filter(plan, source, task.doc_types, relax)
        try:
            for it in deps.retriever.semantic(task.query, flt):
                keep(it)
        except (VectorStoreError, EmbeddingError) as exc:
            warnings.append(f"Semantic search unavailable for {LABEL[source]} ({exc.message}); "
                            "using registry lookups only.")
        for it in deps.retriever.recent(flt, limit=8 if plan.intent in LIST_INTENTS else 4):
            keep(it)
    if plan.identifiers:
        for it in deps.retriever.identifiers(plan.identifiers, source=source):
            keep(it)
    return found, warnings


async def _live_fetch(deps: AgentDeps, plan: Plan, source: str) -> tuple[list[NormalizedDocument], str | None]:
    days = plan.since_days or deps.settings.github_sync_days
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - days * 86400))
    docs: list[NormalizedDocument] = []
    async with deps.gateway.session(source) as s:
        if source == "github":
            names = deps.settings.github_repo_list or [r["full_name"] for r in await s.call("list_repositories", limit=3)]
            for name in names[:3]:
                bundle = {
                    "repo": await s.call("get_repository", full_name=name),
                    "commits": await s.call("list_commits", full_name=name, since=since, limit=15),
                    "issues": await s.call("list_issues", full_name=name, state="all", limit=20),
                    "pull_requests": await s.call("list_pull_requests", full_name=name, state="all", limit=15),
                }
                docs += normalize_repository_bundle(bundle)
        else:
            query = f"newer_than:{days}d" if plan.since_days else deps.settings.gmail_query
            docs += normalize_threads(await s.call("fetch_threads", query=query, limit=15))
    return docs, None


async def retrieval_step(state: AgentState, deps: AgentDeps) -> tuple[dict, str, dict]:
    plan = Plan(**state["plan"])
    relax = bool(state.get("workflow", {}).get("relax"))
    warnings: list[str] = list(state.get("warnings", []))
    live_docs: dict[str, dict] = {}
    per_source: dict[str, list[EvidenceItem]] = {}
    first_retryable: AppError | None = None

    for source in plan.sources:
        if deps.db.count_documents(source=source) > 0:
            found, w = await asyncio.to_thread(_search_indexed, deps, plan, source, relax)
            warnings += w
            per_source[source] = list(found.values())
            continue
        # nothing synced for this source -> go to the source through MCP
        if not deps.gateway.is_connected(source):
            warnings.append(f"{LABEL[source]} is not connected, so no {LABEL[source]} evidence is available.")
            continue
        try:
            docs, _ = await _live_fetch(deps, plan, source)
        except NON_RETRYABLE as exc:
            warnings.append(f"{LABEL[source]} could not be queried: {exc.message}")
            continue
        except AppError as exc:
            first_retryable = first_retryable or exc
            continue
        warnings.append(f"{LABEL[source]} has not been synced; showing live data fetched through MCP "
                        "(run a sync to enable semantic search).")
        for d in docs:
            live_docs[d.doc_id] = d.model_dump(mode="json")
        per_source[source] = [evidence_from_doc(d, origin="live-mcp", score=0.5) for d in docs]

    book = EvidenceBook()
    for source, items in per_source.items():
        items.sort(key=lambda i: (i.score, i.timestamp or ""), reverse=True)
        for it in items[:PER_SOURCE_LIMIT]:
            book.add(it)
    if not book.items and first_retryable:
        raise first_retryable  # nothing usable and the failure may be transient -> workflow agent retries
    if relax and book.items:
        warnings.append("Nothing matched the requested time window/state, so these are the closest matches "
                        "without those filters.")

    summary = (f"{len(book.items)} evidence item(s): "
               + ", ".join(f"{s}={min(len(v), PER_SOURCE_LIMIT)}" for s, v in per_source.items())
               + (" (relaxed filters)" if relax else ""))
    origins: dict[str, int] = {}
    for i in book.items:
        origins[i.origin] = origins.get(i.origin, 0) + 1
    return (
        {"evidence": book.dump(), "warnings": warnings, "live_docs": live_docs},
        summary,
        {"empty": not book.items, "details": {"origins": origins, "relaxed": relax, "warnings": warnings}},
    )
