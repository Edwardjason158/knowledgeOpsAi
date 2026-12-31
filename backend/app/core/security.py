"""API protection: optional bearer token (API_AUTH_TOKEN) checked in constant time."""
from __future__ import annotations

import hmac

from fastapi import Header, HTTPException, Request


async def require_api_token(request: Request, authorization: str | None = Header(default=None)) -> None:
    expected = request.app.state.container.settings.api_auth_token
    if not expected:
        return
    supplied = ""
    if authorization and authorization.lower().startswith("bearer "):
        supplied = authorization[7:].strip()
    if not hmac.compare_digest(supplied.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="Missing or invalid API token")
