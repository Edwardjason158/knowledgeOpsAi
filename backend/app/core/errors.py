"""Typed application errors that map to understandable API error responses."""
from __future__ import annotations

from typing import Any


class AppError(Exception):
    status_code = 500
    code = "internal_error"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None, code: str | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}
        if code:
            self.code = code

    def to_dict(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message, "details": self.details}}


class NotConnectedError(AppError):
    status_code = 409
    code = "not_connected"


class IntegrationAuthError(AppError):
    """Credentials missing, invalid, revoked or expired."""

    status_code = 401
    code = "auth_failed"


class PermissionDeniedError(AppError):
    status_code = 403
    code = "permission_denied"


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class RateLimitError(AppError):
    status_code = 429
    code = "rate_limited"


class UpstreamError(AppError):
    """GitHub / Gmail API or network failure."""

    status_code = 502
    code = "upstream_error"


class McpError(AppError):
    status_code = 502
    code = "mcp_error"


class VectorStoreError(AppError):
    status_code = 503
    code = "vector_store_unavailable"


class EmbeddingError(AppError):
    status_code = 503
    code = "embedding_failed"


class LLMError(AppError):
    status_code = 503
    code = "llm_failed"


class InvalidRequestError(AppError):
    status_code = 400
    code = "invalid_request"


class ConfigurationError(AppError):
    status_code = 400
    code = "not_configured"


# Error codes emitted by the MCP servers -> exception types.
MCP_ERROR_MAP: dict[str, type[AppError]] = {
    "auth_failed": IntegrationAuthError,
    "permission_denied": PermissionDeniedError,
    "not_found": NotFoundError,
    "rate_limited": RateLimitError,
    "upstream_error": UpstreamError,
    "not_configured": ConfigurationError,
}
