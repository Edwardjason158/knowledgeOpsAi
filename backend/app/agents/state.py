"""Shared LangGraph state, dependency container and helpers used by all agents."""
from __future__ import annotations

import operator
import time
from dataclasses import dataclass
from typing import Annotated, Any, Awaitable, Callable, TypedDict

from app.core.config import Settings
from app.core.errors import AppError, LLMError
from app.core.logging import get_logger, log
from app.mcp.client import McpGateway
from app.models.evidence import EvidenceItem
from app.rag.retriever import Retriever
from app.services.db import Database

logger = get_logger("agents")


class AgentState(TypedDict, total=False):
    run_id: str
    question: str
    history: list[dict[str, str]]
    overrides: dict[str, Any]
    plan: dict[str, Any]
    evidence: list[dict[str, Any]]
    live_docs: dict[str, dict[str, Any]]  # documents fetched live via MCP (not in the registry)
    analysis: dict[str, Any]
    verification: dict[str, Any]
    answer: str
    citations: list[str]
    answer_check: dict[str, Any]
    llm_error: str | None
    warnings: list[str]
    step: dict[str, Any]  # result of the last worker step, consumed by the workflow agent
    workflow: dict[str, Any]
    trace: Annotated[list[dict[str, Any]], operator.add]


@dataclass
class AgentDeps:
    settings: Settings
    db: Database
    retriever: Retriever
    gateway: McpGateway
    llm_factory: Callable[[], Any]  # returns a chat model (has `ainvoke`) or raises LLMError


class EvidenceBook:
    """Ordered evidence list with stable E-references."""

    def __init__(self, items: list[dict[str, Any]] | None = None):
        self.items: list[EvidenceItem] = [EvidenceItem(**i) for i in (items or [])]
        self._by_doc = {i.doc_id: i for i in self.items}

    def add(self, item: EvidenceItem) -> EvidenceItem:
        existing = self._by_doc.get(item.doc_id)
        if existing:
            return existing
        item.ref = f"E{len(self.items) + 1}"
        self.items.append(item)
        self._by_doc[item.doc_id] = item
        return item

    def get(self, doc_id: str) -> EvidenceItem | None:
        return self._by_doc.get(doc_id)

    def by_ref(self, ref: str) -> EvidenceItem | None:
        return next((i for i in self.items if i.ref == ref), None)

    def dump(self) -> list[dict[str, Any]]:
        return [i.model_dump() for i in self.items]


def instrumented(name: str, deps: AgentDeps, fn: Callable[[AgentState, AgentDeps], Awaitable[tuple[dict, str, dict]]]):
    """Wrap an agent: timing, structured trace event, and error capture so failures reach the workflow agent
    as data instead of crashing the graph. `fn` returns (state_update, summary, step_extra)."""

    async def node(state: AgentState) -> dict[str, Any]:
        started = time.perf_counter()
        started_at = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
        retryable, error = False, None
        try:
            update, summary, extra = await fn(state, deps)
        except AppError as exc:
            update, summary, extra, error = {}, "", {}, exc.message
            retryable = isinstance(exc, (LLMError,)) or exc.code in ("upstream_error", "mcp_error", "llm_failed")
        except Exception as exc:  # noqa: BLE001
            update, summary, extra, error = {}, "", {}, f"{type(exc).__name__}: {exc}"[:300]
            log(logger, 40, "agent crashed", agent=name, error=type(exc).__name__)
        ms = int((time.perf_counter() - started) * 1000)
        step = {"name": name, "ok": error is None, "error": error, "retryable": retryable, **extra}
        event = {
            "agent": name, "status": "ok" if error is None else "error", "started_at": started_at,
            "duration_ms": ms, "summary": summary or (error or ""), "error": error,
            "details": extra.get("details", {}),
        }
        log(logger, 20, "agent step", agent=name, ok=error is None, ms=ms)
        return {**update, "step": step, "trace": [event]}

    return node
