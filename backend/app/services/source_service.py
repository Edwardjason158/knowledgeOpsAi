"""Live (MCP-backed) queries that power the GitHub and Gmail intelligence pages."""
from __future__ import annotations

import asyncio
from typing import Any

from app.core.config import Settings
from app.core.errors import AppError
from app.integrations.gmail.normalizer import addresses, thread_url
from app.mcp.client import McpGateway
from app.services.db import Database


class SourceQueryService:
    def __init__(self, settings: Settings, gateway: McpGateway, db: Database):
        self._s, self._gw, self._db = settings, gateway, db

    # ---------------- GitHub ----------------
    def _default_repos(self) -> list[str]:
        return self._db.distinct_repos() or self._s.github_repo_list

    async def repositories(self, limit: int = 30) -> list[dict[str, Any]]:
        repos = await self._gw.call("github", "list_repositories", limit=limit)
        synced = set(self._db.distinct_repos())
        return [{**r, "synced": r["full_name"] in synced} for r in repos]

    async def _fan_out(self, repo: str | None, tool: str, **kwargs: Any) -> list[dict[str, Any]]:
        async with self._gw.session("github") as s:
            names = [repo] if repo else (self._default_repos() or
                                         [r["full_name"] for r in await s.call("list_repositories", limit=3)])
            out: list[dict[str, Any]] = []
            for name in names[:5]:
                try:
                    items = await s.call(tool, full_name=name, **kwargs)
                except AppError:
                    if repo:
                        raise
                    continue
                out += [{**i, "repo": name} for i in items]
            return out

    async def commits(self, repo: str | None, since: str | None, until: str | None, branch: str | None,
                      limit: int) -> list[dict[str, Any]]:
        items = await self._fan_out(repo, "list_commits", since=since, until=until, branch=branch, limit=limit)
        return sorted(items, key=lambda c: c.get("date") or "", reverse=True)[:limit]

    async def issues(self, repo: str | None, state: str, since: str | None, limit: int) -> list[dict[str, Any]]:
        items = await self._fan_out(repo, "list_issues", state=state, since=since, limit=limit)
        return sorted(items, key=lambda i: i.get("updated_at") or "", reverse=True)[:limit]

    async def pull_requests(self, repo: str | None, state: str, since: str | None, limit: int) -> list[dict[str, Any]]:
        items = await self._fan_out(repo, "list_pull_requests", state=state, limit=limit)
        if since:
            items = [i for i in items if (i.get("updated_at") or "") >= since]
        return sorted(items, key=lambda i: i.get("updated_at") or "", reverse=True)[:limit]

    async def contributors(self, repo: str | None) -> list[dict[str, Any]]:
        items = await self._fan_out(repo, "list_contributors", limit=20)
        merged: dict[str, dict[str, Any]] = {}
        for c in items:
            m = merged.setdefault(c["login"], {"login": c["login"], "url": c.get("url"), "contributions": 0, "repos": []})
            m["contributions"] += c.get("contributions") or 0
            m["repos"].append(c["repo"])
        return sorted(merged.values(), key=lambda c: c["contributions"], reverse=True)

    # ---------------- Gmail ----------------
    async def messages(self, query: str, limit: int) -> list[dict[str, Any]]:
        msgs = await self._gw.call("gmail", "search_messages", query=query, limit=limit)
        for m in msgs:
            m["url"] = thread_url(m["thread_id"]) if m.get("thread_id") else None
            m["from_address"] = (addresses(m.get("from", "")) or [""])[0]
        return msgs

    async def threads(self, query: str, limit: int) -> list[dict[str, Any]]:
        raw = await self._gw.call("gmail", "fetch_threads", query=query, limit=limit)
        out = []
        for t in raw:
            msgs = t["messages"]
            participants = sorted({a for m in msgs for a in addresses(m.get("from", "")) + addresses(m.get("to", ""))})
            out.append({
                "id": t["id"], "subject": t["subject"], "message_count": len(msgs), "participants": participants,
                "first_date": msgs[0]["date"] if msgs else None, "last_date": msgs[-1]["date"] if msgs else None,
                "last_from": msgs[-1]["from"] if msgs else "", "snippet": msgs[-1]["snippet"] if msgs else "",
                "preview": (msgs[-1].get("body") or msgs[-1].get("snippet") or "")[:500] if msgs else "",
                "url": thread_url(t["id"]),
            })
        return sorted(out, key=lambda t: t["last_date"] or "", reverse=True)
