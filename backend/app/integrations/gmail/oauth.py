"""Google OAuth 2.0 authorisation-code flow (with PKCE) for Gmail, read-only scope."""
from __future__ import annotations

import os
import threading
import time
from typing import Any

import httpx
from google_auth_oauthlib.flow import Flow

from app.core.config import Settings
from app.core.errors import ConfigurationError, IntegrationAuthError

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
AUTH_URI = "https://accounts.google.com/o/oauth2/auth"
TOKEN_URI = "https://oauth2.googleapis.com/token"
REVOKE_URI = "https://oauth2.googleapis.com/revoke"
STATE_TTL = 600


class GmailOAuth:
    def __init__(self, settings: Settings):
        self._s = settings
        self._pending: dict[str, tuple[str | None, float]] = {}
        self._lock = threading.Lock()
        # Google may return a superset of scopes; localhost redirects are plain http during development.
        os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")
        if settings.google_redirect_uri.startswith(("http://localhost", "http://127.0.0.1")):
            os.environ.setdefault("OAUTHLIB_INSECURE_TRANSPORT", "1")

    def _flow(self) -> Flow:
        if not self._s.google_configured:
            raise ConfigurationError(
                "Google OAuth is not configured. Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env "
                "(see README: Gmail setup).", code="gmail_not_configured")
        config = {"web": {
            "client_id": self._s.google_client_id, "client_secret": self._s.google_client_secret,
            "auth_uri": AUTH_URI, "token_uri": TOKEN_URI, "redirect_uris": [self._s.google_redirect_uri]}}
        return Flow.from_client_config(config, scopes=SCOPES, redirect_uri=self._s.google_redirect_uri)

    def authorization_url(self) -> str:
        flow = self._flow()
        url, state = flow.authorization_url(access_type="offline", prompt="consent", include_granted_scopes="true")
        with self._lock:
            now = time.time()
            self._pending = {k: v for k, v in self._pending.items() if now - v[1] < STATE_TTL}
            self._pending[state] = (flow.code_verifier, now)
        return url

    def exchange_code(self, code: str, state: str) -> dict[str, Any]:
        with self._lock:
            pending = self._pending.pop(state, None)
        if pending is None or time.time() - pending[1] > STATE_TTL:
            raise IntegrationAuthError("The Gmail authorisation request expired or is invalid. Start again.")
        flow = self._flow()
        flow.code_verifier = pending[0]
        try:
            flow.fetch_token(code=code)
        except Exception as exc:  # oauthlib raises several error types
            raise IntegrationAuthError(f"Google rejected the authorisation code ({type(exc).__name__}).") from exc
        creds = flow.credentials
        if not creds.refresh_token:
            raise IntegrationAuthError("Google did not return a refresh token. Remove the app's access in your "
                                       "Google account and connect again.")
        return {"refresh_token": creds.refresh_token, "scopes": list(creds.scopes or SCOPES)}

    @staticmethod
    def revoke(token: str) -> bool:
        try:
            return httpx.post(REVOKE_URI, params={"token": token}, timeout=10).status_code == 200
        except httpx.HTTPError:
            return False
