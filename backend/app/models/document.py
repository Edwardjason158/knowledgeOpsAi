"""Domain models shared across the ingestion, retrieval and agent layers."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field

Source = Literal["github", "gmail"]


class NormalizedDocument(BaseModel):
    """Common document structure for all GitHub / Gmail content."""

    doc_id: str
    source: Source
    doc_type: str  # repository | documentation | commit | issue | pull_request | email_thread
    title: str
    content: str
    timestamp: datetime | None = None
    url: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def ts(self) -> int:
        return int(self.timestamp.timestamp()) if self.timestamp else 0

    @property
    def repo(self) -> str | None:
        return self.metadata.get("repo")

    @property
    def state(self) -> str | None:
        return self.metadata.get("state")


class Chunk(BaseModel):
    chunk_id: str
    doc_id: str
    index: int
    total: int
    text: str
    source: Source
    doc_type: str
    title: str
    timestamp: datetime | None = None
    url: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @staticmethod
    def make_id(doc_id: str, index: int) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{doc_id}#{index}"))


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
