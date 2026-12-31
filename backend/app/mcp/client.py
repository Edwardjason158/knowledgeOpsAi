"""MCP client layer: spawns the bundled GitHub / Gmail MCP servers over stdio and calls their tools.

MCP is used strictly for *external tool/data access*. The RAG pipeline (embeddings, Qdrant) is separate.
"""
from __future__ import annotations

import json
import os
import sys
import time
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Protocol

from mcp import Client, StdioServerParameters

from app.core.config import BACKEND_DIR, Settings
from app.core.errors import MCP_ERROR_MAP, AppError, McpError, NotConnectedError
from app.core.logging import get_logger, log
from app.services.token_store import TokenStore

logger = get_logger("mcp.client")

SERVER_MODULES = {
    "github": "app.mcp.servers.github_server",
    "gmail": "app.mcp.servers.gmail_server",
}


def _first_app_error(exc: BaseException) -> AppError | None:
    if isinstance(exc, AppError):
        return exc
    if isinstance(exc, BaseExceptionGroup):
        for sub in exc.exceptions:
            found = _first_app_error(sub)
            if found is not None:
                return found
    return None


class McpSession(Protocol):
    async def call(self, tool: str, **arguments: Any) -> Any: ...
    async def list_tools(self) -> list[str]: ...


class _LiveSession:
    def __init__(self, server: str, client: Client):
        self._server = server
        self._client = client

    async def list_tools(self) -> list[str]:
        return [t.name for t in (await self._client.list_tools()).tools]

    async def call(self, tool: str, **arguments: Any) -> Any:
        started = time.perf_counter()
        try:
            result = await self._client.call_tool(tool, arguments)
        except AppError:
            raise
        except Exception as exc:  # protocol / transport failure
            raise McpError(f"MCP {self._server} server failed during '{tool}': {type(exc).__name__}") from exc
        text = "".join(getattr(c, "text", "") for c in result.content)
        if result.is_error:
            raise McpError(f"MCP {self._server} tool '{tool}' failed unexpectedly.")
        try:
            envelope = json.loads(text)
        except json.JSONDecodeError as exc:
            raise McpError(f"MCP {self._server} tool '{tool}' returned malformed output.") from exc
        log(logger, 20, "mcp tool call", server=self._server, tool=tool, ok=envelope.get("ok"),
            ms=int((time.perf_counter() - started) * 1000))
        if not envelope.get("ok"):
            err = envelope.get("error", {})
            exc_type = MCP_ERROR_MAP.get(err.get("code", ""), McpError)
            raise exc_type(err.get("message", "Unknown MCP error"))
        return envelope.get("data")


class McpGateway:
    """Opens MCP sessions with the right credentials injected into the server process environment."""

    def __init__(self, settings: Settings, tokens: TokenStore):
        self._settings = settings
        self._tokens = tokens

    def credentials_env(self, server: str, override: dict[str, Any] | None = None) -> dict[str, str]:
        if server == "github":
            creds = override or self._tokens.get("github") or {}
            token = creds.get("token") or self._settings.github_token
            if not token:
                raise NotConnectedError("GitHub is not connected. Add an access token in Settings.")
            return {"GITHUB_TOKEN": token, "GITHUB_API_URL": self._settings.github_api_url}
        if server == "gmail":
            creds = override or self._tokens.get("gmail") or {}
            if not creds.get("refresh_token"):
                raise NotConnectedError("Gmail is not connected. Authorise Gmail in Settings.")
            return {
                "GOOGLE_CLIENT_ID": self._settings.google_client_id,
                "GOOGLE_CLIENT_SECRET": self._settings.google_client_secret,
                "GOOGLE_REFRESH_TOKEN": creds["refresh_token"],
            }
        raise McpError(f"Unknown MCP server '{server}'")

    def is_connected(self, server: str) -> bool:
        try:
            self.credentials_env(server)
            return True
        except NotConnectedError:
            return False

    @asynccontextmanager
    async def session(self, server: str, credentials: dict[str, Any] | None = None) -> AsyncIterator[McpSession]:
        env = {**os.environ, **self.credentials_env(server, credentials), "PYTHONUNBUFFERED": "1"}
        # never leak unrelated secrets into the child process
        for k in ("OPENROUTER_API_KEY", "API_AUTH_TOKEN", "QDRANT_API_KEY", "TOKEN_ENCRYPTION_KEY"):
            env.pop(k, None)
        params = StdioServerParameters(
            command=sys.executable, args=["-m", SERVER_MODULES[server]], env=env, cwd=str(BACKEND_DIR)
        )
        try:
            async with Client(params, read_timeout_seconds=self._settings.mcp_timeout_seconds) as client:
                yield _LiveSession(server, client)
        except AppError:
            raise
        except Exception as exc:
            # an AppError raised inside the client's task group arrives wrapped in an ExceptionGroup: unwrap it
            inner = _first_app_error(exc)
            if inner is not None:
                raise inner from None
            raise McpError(f"Could not start or talk to the {server} MCP server: {type(exc).__name__}") from exc

    async def call(self, server: str, tool: str, credentials: dict[str, Any] | None = None, **arguments: Any) -> Any:
        async with self.session(server, credentials) as s:
            return await s.call(tool, **arguments)
