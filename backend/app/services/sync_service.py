"""Synchronisation: collect via MCP -> normalise -> chunk -> embed -> Qdrant, with per-source status tracking."""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from app.core.config import Settings
from app.core.errors import AppError, IntegrationAuthError, NotFoundError, PermissionDeniedError, RateLimitError
from app.core.logging import get_logger, log
from app.integrations.github.normalizer import normalize_repository_bundle
from app.integrations.gmail.normalizer import normalize_threads
from app.mcp.client import McpGateway, McpSession
from app.models.document import parse_dt
from app.rag.pipeline import IngestionPipeline
from app.services.db import Database

logger = get_logger("sync")
FATAL = (IntegrationAuthError, RateLimitError, PermissionDeniedError)


class SyncService:
    def __init__(self, settings: Settings, gateway: McpGateway, ingestion: IngestionPipeline, db: Database):
        self._s, self._gw, self._ingest, self._db = settings, gateway, ingestion, db
        self._lock = asyncio.Lock()
        self.progress: dict[str, Any] = {"running": False, "message": None, "started_at": None, "results": {}}
        self._task: asyncio.Task | None = None

    # ---------- background control ----------
    def start(self, sources: list[str], *, repos: list[str] | None = None, days: int | None = None,
              gmail_query: str | None = None, max_threads: int | None = None) -> bool:
        if self.progress["running"]:
            return False
        self.progress = {"running": True, "message": "Starting…", "started_at": datetime.now(timezone.utc).isoformat(),
                         "results": {}}
        self._task = asyncio.create_task(self._run(sources, repos, days, gmail_query, max_threads))
        return True

    async def _run(self, sources, repos, days, gmail_query, max_threads) -> None:
        try:
            await self.sync(sources, repos=repos, days=days, gmail_query=gmail_query, max_threads=max_threads)
        finally:
            self.progress["running"] = False
            self.progress["message"] = "Finished"

    async def sync(self, sources: list[str], *, repos: list[str] | None = None, days: int | None = None,
                   gmail_query: str | None = None, max_threads: int | None = None) -> dict[str, Any]:
        results: dict[str, Any] = self.progress.setdefault("results", {})
        async with self._lock:
            for source in sources:
                self.progress["message"] = f"Syncing {source}…"
                if not self._gw.is_connected(source):
                    results[source] = {"ok": False, "error": f"{source} is not connected", "documents": 0}
                    continue
                started = time.time()
                try:
                    if source == "github":
                        res = await self._sync_github(repos, days or self._s.github_sync_days)
                    else:
                        res = await self._sync_gmail(gmail_query or self._s.gmail_query,
                                                     max_threads or self._s.gmail_max_threads)
                    errors = res.pop("errors", [])
                    self._db.record_sync(source, ok=True, error="; ".join(errors)[:500] or None, stats=res)
                    results[source] = {"ok": True, **res, "errors": errors, "seconds": round(time.time() - started, 1)}
                except AppError as exc:
                    self._db.record_sync(source, ok=False, error=exc.message)
                    results[source] = {"ok": False, "error": exc.message, "code": exc.code, "documents": 0}
                except Exception as exc:  # noqa: BLE001
                    log(logger, 40, "sync crashed", source=source, error=type(exc).__name__)
                    self._db.record_sync(source, ok=False, error=f"{type(exc).__name__}")
                    results[source] = {"ok": False, "error": f"Unexpected error: {type(exc).__name__}", "documents": 0}
        return results

    # ---------- GitHub ----------
    async def _resolve_repos(self, s: McpSession, requested: list[str] | None) -> list[str]:
        if requested:
            return requested
        if self._s.github_repo_list:
            return self._s.github_repo_list
        return [r["full_name"] for r in await s.call("list_repositories", limit=self._s.github_max_repos)]

    async def _collect_repo(self, s: McpSession, name: str, since: str, days: int) -> dict[str, Any]:
        m = self._s
        repo = await s.call("get_repository", full_name=name)
        bundle: dict[str, Any] = {
            "repo": repo,
            "branches": await s.call("list_branches", full_name=name, limit=30),
            "contributors": await s.call("list_contributors", full_name=name, limit=20),
            "docs": await s.call("get_repository_docs", full_name=name),
            "commits": await s.call("list_commits", full_name=name, since=since, limit=m.github_max_commits),
        }
        # open items regardless of age (unresolved work) + recently closed ones
        issues = {i["number"]: i for i in await s.call("list_issues", full_name=name, state="open", limit=m.github_max_issues)}
        for i in await s.call("list_issues", full_name=name, state="closed", since=since, limit=m.github_max_issues):
            issues.setdefault(i["number"], i)
        prs = {p["number"]: p for p in await s.call("list_pull_requests", full_name=name, state="open", limit=m.github_max_issues)}
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        for p in await s.call("list_pull_requests", full_name=name, state="closed", limit=m.github_max_issues):
            if (parse_dt(p.get("updated_at")) or cutoff) >= cutoff:
                prs.setdefault(p["number"], p)
        bundle["issues"], bundle["pull_requests"] = list(issues.values()), list(prs.values())
        comments: dict[int, list] = {}
        commented = [x for x in [*bundle["issues"], *bundle["pull_requests"]] if x.get("comments", 0) > 0][:25]
        for x in commented:
            comments[x["number"]] = await s.call("list_issue_comments", full_name=name, number=x["number"], limit=10)
        bundle["comments"] = comments
        return bundle

    async def _sync_github(self, repos: list[str] | None, days: int) -> dict[str, Any]:
        since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
        totals: dict[str, int] = {}
        errors: list[str] = []
        doc_count = chunk_count = 0
        synced_repos: list[str] = []
        async with self._gw.session("github") as s:
            names = await self._resolve_repos(s, repos)
            for name in names:
                self.progress["message"] = f"Syncing GitHub repository {name}…"
                try:
                    docs = normalize_repository_bundle(await self._collect_repo(s, name, since, days))
                except FATAL:
                    raise
                except AppError as exc:
                    errors.append(f"{name}: {exc.message}")
                    continue
                stats = await asyncio.to_thread(self._ingest.ingest, docs)
                doc_count += stats.documents; chunk_count += stats.chunks; synced_repos.append(name)
                for d in docs:
                    totals[d.doc_type] = totals.get(d.doc_type, 0) + 1
        if not synced_repos and errors:
            raise AppError("; ".join(errors)[:400], code="sync_failed")
        return {"documents": doc_count, "chunks": chunk_count, "by_type": totals, "repositories": synced_repos,
                "window_days": days, "errors": errors}

    # ---------- Gmail ----------
    async def _sync_gmail(self, query: str, limit: int) -> dict[str, Any]:
        self.progress["message"] = "Fetching Gmail threads…"
        threads = await self._gw.call("gmail", "fetch_threads", query=query, limit=limit)
        docs = normalize_threads(threads)
        stats = await asyncio.to_thread(self._ingest.ingest, docs)
        return {"documents": stats.documents, "chunks": stats.chunks, "by_type": {"email_thread": stats.documents},
                "messages": sum(d.metadata.get("message_count", 0) for d in docs), "query": query, "errors": []}
