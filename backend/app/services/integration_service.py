"""Connection management for GitHub and Gmail: connect, status, verify, disconnect (+ stored data removal)."""
from __future__ import annotations

import asyncio
from typing import Any

from app.core.config import Settings
from app.core.errors import AppError, IntegrationAuthError, NotConnectedError
from app.core.logging import get_logger, log
from app.integrations.gmail.oauth import GmailOAuth
from app.mcp.client import McpGateway
from app.rag.pipeline import IngestionPipeline
from app.services.db import Database
from app.services.token_store import TokenStore

logger = get_logger("integrations")

DATA_SOURCES = {
    "github": ["Repositories", "Branches", "Commits", "Issues", "Pull requests", "Contributors", "README / docs"],
    "gmail": ["Email threads", "Messages", "Senders & recipients", "Subjects & dates"],
}


class IntegrationService:
    def __init__(self, settings: Settings, tokens: TokenStore, gateway: McpGateway, db: Database,
                 ingestion: IngestionPipeline, oauth: GmailOAuth):
        self._s, self._tokens, self._gw, self._db, self._ingest, self._oauth = settings, tokens, gateway, db, ingestion, oauth
        self._health: dict[str, str | None] = {"github": None, "gmail": None}  # last auth problem seen

    # ---------- status ----------
    def _entry(self, provider: str, verify_result: dict[str, Any] | None = None) -> dict[str, Any]:
        record = self._tokens.get(provider) or {}
        env_token = provider == "github" and bool(self._s.github_token)
        connected = self._gw.is_connected(provider)
        sync = self._db.get_sync_state(provider)
        error = self._health.get(provider) or sync["last_error"]
        return {
            "provider": provider, "connected": connected,
            "auth_method": ("Personal access token (read-only)" if provider == "github"
                            else "OAuth 2.0 (gmail.readonly)") if connected else None,
            "credential_source": "stored" if record else ("environment" if env_token else None),
            "account": record.get("account") if connected else None,
            "last_sync_at": sync["last_success_at"], "last_attempt_at": sync["last_attempt_at"],
            "last_error": error, "sync_stats": sync["stats"], "data_sources": DATA_SOURCES[provider],
            "configured": True if provider == "github" else self._s.google_configured,
            "needs_reauth": bool(self._health.get(provider)),
        }

    def status(self) -> dict[str, Any]:
        return {"github": self._entry("github"), "gmail": self._entry("gmail")}

    async def verify(self, provider: str) -> dict[str, Any]:
        """Live check through MCP; detects expired / revoked credentials."""
        tool = "get_authenticated_user" if provider == "github" else "get_profile"
        try:
            account = await self._gw.call(provider, tool)
            self._health[provider] = None
            record = self._tokens.get(provider)
            if record is not None:
                record["account"] = account
                self._tokens.set(provider, record)
        except IntegrationAuthError as exc:
            self._health[provider] = exc.message
        except NotConnectedError:
            pass
        return self._entry(provider)

    # ---------- GitHub ----------
    async def connect_github(self, token: str) -> dict[str, Any]:
        account = await self._gw.call("github", "get_authenticated_user", credentials={"token": token})
        self._tokens.set("github", {"token": token, "account": account})
        self._health["github"] = None
        log(logger, 20, "github connected", login=account.get("login"))
        return self._entry("github")

    # ---------- Gmail ----------
    def gmail_authorization_url(self) -> str:
        return self._oauth.authorization_url()

    async def complete_gmail(self, code: str, state: str) -> dict[str, Any]:
        creds = await asyncio.to_thread(self._oauth.exchange_code, code, state)
        account = await self._gw.call("gmail", "get_profile", credentials=creds)
        self._tokens.set("gmail", {**creds, "account": account})
        self._health["gmail"] = None
        log(logger, 20, "gmail connected")
        return self._entry("gmail")

    # ---------- disconnect ----------
    async def disconnect(self, provider: str) -> dict[str, Any]:
        record = self._tokens.get(provider) or {}
        if provider == "gmail" and record.get("refresh_token"):
            await asyncio.to_thread(self._oauth.revoke, record["refresh_token"])
        self._tokens.delete(provider)
        removed = await asyncio.to_thread(self._ingest.remove_source, provider)
        self._db.clear_sync_state(provider)
        self._health[provider] = None
        log(logger, 20, "integration disconnected", provider=provider, documents_removed=removed)
        return {**self._entry(provider), "documents_removed": removed}
