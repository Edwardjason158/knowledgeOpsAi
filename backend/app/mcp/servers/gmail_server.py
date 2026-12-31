"""Gmail MCP server (read-only, gmail.readonly scope), speaking MCP over stdio.

Credentials come from the environment of the spawned process:
    GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REFRESH_TOKEN
The refresh token is exchanged for short-lived access tokens automatically.
Run:  python -m app.mcp.servers.gmail_server
"""
from __future__ import annotations

import os
from typing import Any

from google.auth.exceptions import RefreshError, TransportError
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from mcp.server.mcpserver import MCPServer

from app.integrations.gmail.parsing import parse_message
from app.mcp.servers.common import ToolError, configure_server_logging, envelope

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
TOKEN_URI = "https://oauth2.googleapis.com/token"

mcp = MCPServer("knowledgeops-gmail", instructions="Read-only Gmail access: threads, messages, profile.")


def _service():
    refresh = os.environ.get("GOOGLE_REFRESH_TOKEN", "")
    cid, secret = os.environ.get("GOOGLE_CLIENT_ID", ""), os.environ.get("GOOGLE_CLIENT_SECRET", "")
    if not (refresh and cid and secret):
        raise ToolError("auth_failed", "Gmail is not connected: OAuth credentials are missing.")
    creds = Credentials(token=None, refresh_token=refresh, client_id=cid, client_secret=secret,
                        token_uri=TOKEN_URI, scopes=SCOPES)
    try:
        creds.refresh(Request())
    except RefreshError as exc:
        raise ToolError("auth_failed", "Gmail authorisation expired or was revoked. Reconnect Gmail.") from exc
    except TransportError as exc:
        raise ToolError("upstream_error", "Network error while refreshing the Gmail token.") from exc
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def _execute(request: Any) -> Any:
    try:
        return request.execute()
    except HttpError as exc:
        status = exc.resp.status
        if status == 401:
            raise ToolError("auth_failed", "Gmail rejected the access token.") from exc
        if status == 403:
            reason = str(exc).lower()
            if "ratelimit" in reason or "quota" in reason:
                raise ToolError("rate_limited", "Gmail API quota or rate limit reached.") from exc
            raise ToolError("permission_denied", "Gmail permission denied (is the gmail.readonly scope granted?).") from exc
        if status == 429:
            raise ToolError("rate_limited", "Gmail API rate limit reached.") from exc
        if status == 404:
            raise ToolError("not_found", "Gmail message or thread not found.") from exc
        raise ToolError("upstream_error", f"Gmail API error {status}.") from exc
    except OSError as exc:
        raise ToolError("upstream_error", f"Network error talking to Gmail: {type(exc).__name__}") from exc


def _thread_view(thread: dict[str, Any]) -> dict[str, Any]:
    messages = [parse_message(m) for m in thread.get("messages", [])]
    return {
        "id": thread["id"], "subject": messages[0]["subject"] if messages else "(no subject)",
        "messages": messages,
    }


@mcp.tool()
@envelope
def get_profile() -> dict:
    """Authenticated Gmail account (email address, message totals)."""
    svc = _service()
    p = _execute(svc.users().getProfile(userId="me"))
    return {"email": p["emailAddress"], "messages_total": p.get("messagesTotal"), "threads_total": p.get("threadsTotal")}


@mcp.tool()
@envelope
def list_threads(query: str = "newer_than:30d", limit: int = 20) -> list[dict]:
    """Search threads using Gmail query syntax; returns ids and snippets."""
    svc = _service()
    out: list[dict] = []
    token = None
    while len(out) < limit:
        resp = _execute(svc.users().threads().list(
            userId="me", q=query, maxResults=min(100, limit - len(out)), pageToken=token))
        out.extend({"id": t["id"], "snippet": t.get("snippet", "")} for t in resp.get("threads", []))
        token = resp.get("nextPageToken")
        if not token:
            break
    return out[:limit]


@mcp.tool()
@envelope
def get_thread(thread_id: str) -> dict:
    """A full thread: every message with sender, recipients, date and body text."""
    svc = _service()
    return _thread_view(_execute(svc.users().threads().get(userId="me", id=thread_id, format="full")))


@mcp.tool()
@envelope
def fetch_threads(query: str = "newer_than:30d", limit: int = 20) -> list[dict]:
    """Search and return full threads in one call (used for synchronisation)."""
    svc = _service()
    ids: list[str] = []
    token = None
    while len(ids) < limit:
        resp = _execute(svc.users().threads().list(
            userId="me", q=query, maxResults=min(100, limit - len(ids)), pageToken=token))
        ids.extend(t["id"] for t in resp.get("threads", []))
        token = resp.get("nextPageToken")
        if not token:
            break
    return [_thread_view(_execute(svc.users().threads().get(userId="me", id=i, format="full"))) for i in ids[:limit]]


@mcp.tool()
@envelope
def search_messages(query: str = "newer_than:30d", limit: int = 20) -> list[dict]:
    """Search individual messages; returns headers and snippets (no bodies)."""
    svc = _service()
    resp = _execute(svc.users().messages().list(userId="me", q=query, maxResults=min(100, limit)))
    out = []
    for m in resp.get("messages", [])[:limit]:
        msg = _execute(svc.users().messages().get(
            userId="me", id=m["id"], format="metadata", metadataHeaders=["From", "To", "Subject", "Date"]))
        parsed = parse_message(msg)
        parsed.pop("body", None)
        out.append(parsed)
    return out


if __name__ == "__main__":
    configure_server_logging()
    mcp.run("stdio")
