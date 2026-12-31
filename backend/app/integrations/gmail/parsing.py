"""Email parsing helpers (pure functions, used by the Gmail MCP server)."""
from __future__ import annotations

import base64
import re
from datetime import datetime, timezone
from html import unescape
from typing import Any

MAX_BODY_CHARS = 6000

_QUOTE_HEADER = re.compile(r"^(On .{5,200} wrote:|-{2,}\s*Original Message\s*-{2,}|From:.*Sent:.*)$", re.I)


def b64url_decode(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")


def html_to_text(html: str) -> str:
    html = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", html)
    html = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</tr>", "\n", html)
    text = re.sub(r"<[^>]+>", " ", html)
    return re.sub(r"[ \t]+", " ", unescape(text))


def strip_quoted_reply(text: str) -> str:
    """Drop quoted history ('> ...' lines and everything after 'On ... wrote:')."""
    kept: list[str] = []
    for line in text.splitlines():
        if _QUOTE_HEADER.match(line.strip()):
            break
        if line.lstrip().startswith(">"):
            continue
        kept.append(line.rstrip())
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()


def extract_body(payload: dict[str, Any]) -> str:
    """Prefer text/plain; fall back to text/html converted to text."""
    plain: list[str] = []
    html: list[str] = []

    def walk(part: dict[str, Any]) -> None:
        mime = part.get("mimeType", "")
        data = (part.get("body") or {}).get("data")
        if data and mime == "text/plain":
            plain.append(b64url_decode(data))
        elif data and mime == "text/html":
            html.append(html_to_text(b64url_decode(data)))
        for sub in part.get("parts") or []:
            walk(sub)

    walk(payload)
    raw = "\n".join(plain) if plain else "\n".join(html)
    return strip_quoted_reply(raw)[:MAX_BODY_CHARS]


def header_map(payload: dict[str, Any]) -> dict[str, str]:
    return {h["name"].lower(): h["value"] for h in payload.get("headers", [])}


def parse_message(msg: dict[str, Any]) -> dict[str, Any]:
    payload = msg.get("payload", {})
    h = header_map(payload)
    internal = msg.get("internalDate")
    date_iso = (
        datetime.fromtimestamp(int(internal) / 1000, tz=timezone.utc).isoformat() if internal else None
    )
    return {
        "id": msg["id"], "thread_id": msg.get("threadId"), "subject": h.get("subject", "(no subject)"),
        "from": h.get("from", ""), "to": h.get("to", ""), "cc": h.get("cc", ""), "date": date_iso,
        "labels": msg.get("labelIds", []), "snippet": msg.get("snippet", ""), "body": extract_body(payload),
    }
