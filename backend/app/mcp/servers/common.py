"""Shared helpers for the bundled MCP servers.

The MCP v2 SDK hides tool exception messages from clients, so every tool returns a JSON envelope:
    {"ok": true,  "data": ...}
    {"ok": false, "error": {"code": "...", "message": "..."}}
All bundled tools are READ-ONLY.
"""
from __future__ import annotations

import functools
import inspect
import json
import logging
import sys
from typing import Any, Callable


class ToolError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def configure_server_logging() -> None:
    # stdout is the MCP transport; logs MUST go to stderr.
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")


def envelope(fn: Callable[..., Any]) -> Callable[..., str]:
    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> str:
        try:
            return json.dumps({"ok": True, "data": fn(*args, **kwargs)}, default=str)
        except ToolError as exc:
            return json.dumps({"ok": False, "error": {"code": exc.code, "message": exc.message}})
        except Exception as exc:  # noqa: BLE001 - convert everything into a structured error
            logging.getLogger(fn.__module__).exception("tool %s crashed", fn.__name__)
            return json.dumps(
                {"ok": False, "error": {"code": "upstream_error", "message": f"{type(exc).__name__}: {exc}"[:300]}}
            )

    # Tools return a JSON string whatever the wrapped function returns.
    wrapper.__signature__ = inspect.signature(fn).replace(return_annotation=str)  # type: ignore[attr-defined]
    wrapper.__annotations__ = {**fn.__annotations__, "return": str}
    return wrapper
