"""Convert Gmail MCP thread output into NormalizedDocument objects (one document per thread)."""
from __future__ import annotations

import re
from email.utils import getaddresses

from app.models.document import NormalizedDocument, parse_dt

MESSAGE_SEP = "\n\n=== message ===\n"
_EMAIL_RE = re.compile(r"[\w.+\-]+@[\w\-]+\.[\w.\-]+")


def addresses(value: str) -> list[str]:
    return sorted({a.lower() for _, a in getaddresses([value or ""]) if a})


def thread_url(thread_id: str) -> str:
    return f"https://mail.google.com/mail/u/0/#all/{thread_id}"


def thread_doc(thread: dict) -> NormalizedDocument | None:
    messages = thread.get("messages", [])
    if not messages:
        return None
    subject = thread.get("subject") or "(no subject)"
    senders: list[str] = []
    recipients: list[str] = []
    blocks: list[str] = []
    for m in messages:
        senders += addresses(m.get("from", ""))
        recipients += addresses(m.get("to", "")) + addresses(m.get("cc", ""))
        body = (m.get("body") or m.get("snippet") or "").strip()
        blocks.append(
            f"From: {m.get('from', '')}\nTo: {m.get('to', '')}\nDate: {m.get('date')}\n\n{body}"
        )
    dates = [parse_dt(m.get("date")) for m in messages if m.get("date")]
    dates = [d for d in dates if d]
    content = f"Subject: {subject}" + MESSAGE_SEP + MESSAGE_SEP.join(blocks)
    return NormalizedDocument(
        doc_id=f"gmail:thread:{thread['id']}", source="gmail", doc_type="email_thread", title=subject,
        content=content, timestamp=max(dates) if dates else None, url=thread_url(thread["id"]),
        metadata={
            "thread_id": thread["id"], "message_count": len(messages),
            "message_ids": [m["id"] for m in messages],
            "senders": sorted(set(senders)), "recipients": sorted(set(recipients) - set(senders)),
            "first_date": min(dates).isoformat() if dates else None,
            "last_date": max(dates).isoformat() if dates else None,
            "labels": sorted({lbl for m in messages for lbl in m.get("labels", [])}),
            "last_from": messages[-1].get("from", ""),
        },
    )


def normalize_threads(threads: list[dict]) -> list[NormalizedDocument]:
    return [d for d in (thread_doc(t) for t in threads) if d]
