"""FastAPI routers, grouped by module (auth, github, gmail, knowledge, chat, analytics, agents)."""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import RedirectResponse

from app.container import Container
from app.core.errors import AppError, InvalidRequestError, NotFoundError
from app.core.security import require_api_token
from app.schemas.requests import ChatRequest, GitHubConnectRequest, SummaryRequest, SyncRequest
from app.vector_store.qdrant_store import SearchFilter

Provider = Literal["github", "gmail"]


def get_container(request: Request) -> Container:
    return request.app.state.container


def _iso(value: str | None, end_of_day: bool = False) -> str | None:
    """Accept YYYY-MM-DD or a full ISO timestamp; return an ISO-8601 UTC string for the GitHub API."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise InvalidRequestError(f"Invalid date '{value}'. Use YYYY-MM-DD.", code="invalid_date") from exc
    if len(value) == 10 and end_of_day:
        dt = dt.replace(hour=23, minute=59, second=59)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


protected = [Depends(require_api_token)]

# ------------------------------------------------------------------ auth
auth = APIRouter(prefix="/api/auth", tags=["Authentication"])


@auth.get("/status", dependencies=protected)
async def auth_status(verify: bool = False, c: Container = Depends(get_container)):
    if verify:
        for p in ("github", "gmail"):
            if c.gateway.is_connected(p):
                await c.integrations.verify(p)
    return c.integrations.status()


@auth.post("/github/connect", dependencies=protected)
async def connect_github(body: GitHubConnectRequest, c: Container = Depends(get_container)):
    return await c.integrations.connect_github(body.token)


@auth.post("/gmail/connect", dependencies=protected)
async def connect_gmail(c: Container = Depends(get_container)):
    return {"authorization_url": c.integrations.gmail_authorization_url()}


@auth.get("/gmail/callback", include_in_schema=False)
async def gmail_callback(code: str | None = None, state: str | None = None, error: str | None = None,
                         c: Container = Depends(get_container)):
    """Browser redirect target of Google's consent screen (not called by the SPA, so no bearer token)."""
    base = f"{c.settings.frontend_url.rstrip('/')}/settings"
    if error or not code or not state:
        return RedirectResponse(f"{base}?{urlencode({'gmail': 'error', 'message': error or 'Authorisation was cancelled'})}")
    try:
        await c.integrations.complete_gmail(code, state)
    except AppError as exc:
        return RedirectResponse(f"{base}?{urlencode({'gmail': 'error', 'message': exc.message})}")
    return RedirectResponse(f"{base}?gmail=connected")


@auth.delete("/{provider}", dependencies=protected)
async def disconnect(provider: Provider, c: Container = Depends(get_container)):
    """Disconnect and remove the stored credentials and every document synced from that provider."""
    return await c.integrations.disconnect(provider)


# ------------------------------------------------------------------ github
github = APIRouter(prefix="/api/github", tags=["GitHub"], dependencies=protected)
Repo = Query(default=None, pattern=r"^[\w.\-]+/[\w.\-]+$", description="owner/name; omit for synced repositories")


@github.get("/repositories")
async def repositories(limit: int = Query(30, ge=1, le=100), c: Container = Depends(get_container)):
    return {"items": await c.sources.repositories(limit)}


@github.get("/commits")
async def commits(repo: str | None = Repo, since: str | None = None, until: str | None = None,
                  branch: str | None = None, limit: int = Query(30, ge=1, le=100), c: Container = Depends(get_container)):
    return {"items": await c.sources.commits(repo, _iso(since), _iso(until, True), branch, limit)}


@github.get("/issues")
async def issues(repo: str | None = Repo, state: Literal["open", "closed", "all"] = "all", since: str | None = None,
                 limit: int = Query(30, ge=1, le=100), c: Container = Depends(get_container)):
    return {"items": await c.sources.issues(repo, state, _iso(since), limit)}


@github.get("/pull-requests")
async def pull_requests(repo: str | None = Repo, state: Literal["open", "closed", "all"] = "all",
                        since: str | None = None, limit: int = Query(30, ge=1, le=100),
                        c: Container = Depends(get_container)):
    return {"items": await c.sources.pull_requests(repo, state, _iso(since), limit)}


@github.get("/contributors")
async def contributors(repo: str | None = Repo, c: Container = Depends(get_container)):
    return {"items": await c.sources.contributors(repo)}


# ------------------------------------------------------------------ gmail
gmail = APIRouter(prefix="/api/gmail", tags=["Gmail"], dependencies=protected)


@gmail.get("/messages")
async def messages(q: str = Query("newer_than:30d", max_length=300), limit: int = Query(20, ge=1, le=50),
                   c: Container = Depends(get_container)):
    return {"items": await c.sources.messages(q, limit)}


@gmail.get("/threads")
async def threads(q: str = Query("newer_than:30d", max_length=300), limit: int = Query(20, ge=1, le=50),
                  c: Container = Depends(get_container)):
    return {"items": await c.sources.threads(q, limit)}


@gmail.get("/summary")
async def gmail_summary(days: int = Query(7, ge=1, le=90), c: Container = Depends(get_container)):
    """Conversation summary + important decisions, produced by the multi-agent workflow."""
    return await c.chat.summarize("email", days)


# ------------------------------------------------------------------ knowledge base
knowledge = APIRouter(prefix="/api/knowledge", tags=["Knowledge Base"], dependencies=protected)


@knowledge.post("/sync", status_code=202)
async def sync(body: SyncRequest | None = None, c: Container = Depends(get_container)):
    body = body or SyncRequest()
    started = c.sync.start(body.sources, repos=body.repos, days=body.days, gmail_query=body.gmail_query,
                           max_threads=body.max_threads)
    return {"started": started, "progress": c.sync.progress,
            **({} if started else {"message": "A synchronisation is already running."})}


@knowledge.get("/status")
async def knowledge_status(c: Container = Depends(get_container)):
    db = c.db
    return {
        "sync": c.sync.progress,
        "sources": {s: {"documents": db.count_documents(source=s), "state": db.get_sync_state(s)} for s in ("github", "gmail")},
        "by_type": {t: db.count_documents(doc_types=[t]) for t in
                    ("repository", "documentation", "commit", "issue", "pull_request", "email_thread")},
        "vector_store": {**await asyncio.to_thread(c.store.health), "collection": c.settings.qdrant_collection,
                         "mode": "server" if c.settings.qdrant_url else "embedded"},
        "embedding_model": c.embedder.name,
        "chunking": {"size": c.settings.chunk_size, "overlap": c.settings.chunk_overlap},
        "repositories": db.distinct_repos(),
    }


@knowledge.get("/search")
async def knowledge_search(q: str = Query(..., min_length=2, max_length=500), source: Provider | None = None,
                           doc_type: str | None = Query(None, pattern=r"^[a-z_]+$"), repo: str | None = Repo,
                           days: int | None = Query(None, ge=1, le=365), limit: int = Query(8, ge=1, le=25),
                           c: Container = Depends(get_container)):
    flt = SearchFilter(source=source, doc_types=[doc_type] if doc_type else None, repo=repo,
                       since_ts=int(time.time()) - days * 86400 if days else None)
    items = await asyncio.to_thread(c.retriever.semantic, q, flt, limit)
    for n, i in enumerate(items, 1):
        i.ref = f"S{n}"
    return {"query": q, "items": [i.model_dump() for i in items], "count": len(items)}


@knowledge.get("/documents")
async def documents(source: Provider | None = None, doc_type: str | None = Query(None, pattern=r"^[a-z_]+$"),
                    repo: str | None = Repo, state: str | None = Query(None, pattern=r"^[a-z]+$"),
                    q: str | None = Query(None, max_length=200), limit: int = Query(25, ge=1, le=100),
                    offset: int = Query(0, ge=0), c: Container = Depends(get_container)):
    f = dict(source=source, doc_types=[doc_type] if doc_type else None, repo=repo, state=state, text=q)
    docs = c.db.list_documents(**f, limit=limit, offset=offset)
    return {"total": c.db.count_documents(**f), "items": [
        {"doc_id": d.doc_id, "source": d.source, "doc_type": d.doc_type, "title": d.title, "url": d.url,
         "timestamp": d.timestamp.isoformat() if d.timestamp else None, "repo": d.repo, "state": d.state,
         "excerpt": " ".join(d.content.split())[:300]} for d in docs]}


@knowledge.get("/documents/detail")
async def document_detail(doc_id: str = Query(..., max_length=300), c: Container = Depends(get_container)):
    doc = c.db.get_document(doc_id)
    if not doc:
        raise NotFoundError("Document not found in the knowledge base.")
    return doc.model_dump(mode="json")


@knowledge.post("/reset")
async def reset(c: Container = Depends(get_container)):
    """Delete all synced documents and vectors (credentials stay connected)."""
    await asyncio.to_thread(c.ingestion.reset)
    return {"reset": True}


# ------------------------------------------------------------------ chat
chat = APIRouter(prefix="/api", tags=["AI Assistant"], dependencies=protected)


@chat.post("/chat")
async def post_chat(body: ChatRequest, c: Container = Depends(get_container)):
    return await c.chat.ask(body.message, body.session_id)


@chat.get("/chat/history")
async def chat_history(session_id: str | None = Query(None, max_length=64), c: Container = Depends(get_container)):
    return c.chat.history(session_id)


@chat.delete("/chat/history")
async def clear_history(c: Container = Depends(get_container)):
    c.chat.clear_history()
    return {"cleared": True}


@chat.post("/summaries")
async def summaries(body: SummaryRequest, c: Container = Depends(get_container)):
    return await c.chat.summarize(body.kind, body.days)


@chat.get("/evidence")
async def evidence(limit: int = Query(20, ge=1, le=100), c: Container = Depends(get_container)):
    return {"items": c.chat.evidence_log(limit)}


# ------------------------------------------------------------------ analytics
analytics = APIRouter(prefix="/api/analytics", tags=["Analytics"], dependencies=protected)


@analytics.get("/overview")
async def analytics_overview(c: Container = Depends(get_container)):
    return c.analytics.overview()


@analytics.get("/activity")
async def analytics_activity(days: int = Query(30, ge=1, le=180), c: Container = Depends(get_container)):
    return c.analytics.activity(days)


# ------------------------------------------------------------------ agents
agents = APIRouter(prefix="/api/agents", tags=["Agents"], dependencies=protected)


@agents.get("/status")
async def agents_status(c: Container = Depends(get_container)):
    return c.chat.agent_status()


@agents.get("/activity")
async def agents_activity(limit: int = Query(20, ge=1, le=100), c: Container = Depends(get_container)):
    return {"items": c.chat.agent_activity(limit)}


routers = [auth, github, gmail, knowledge, chat, analytics, agents]
