"""Evidence items: the unit passed between retrieval, analysis, verification and generation."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Origin = Literal["semantic", "identifier", "recent", "live-mcp", "analysis"]


class EvidenceItem(BaseModel):
    ref: str = ""  # E1, E2 ... assigned after ranking
    doc_id: str
    source: Literal["github", "gmail"]
    doc_type: str
    title: str
    excerpt: str
    timestamp: str | None = None
    url: str | None = None
    score: float = 0.0
    origin: Origin = "semantic"
    metadata: dict[str, Any] = Field(default_factory=dict)
    verified: bool | None = None
    verification_note: str | None = None
