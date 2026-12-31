"""Request bodies (validated by Pydantic)."""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

REPO_RE = re.compile(r"^[\w.\-]+/[\w.\-]+$")


class GitHubConnectRequest(BaseModel):
    token: str = Field(min_length=20, max_length=255, description="GitHub personal access token (read-only)")

    @field_validator("token")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if " " in v:
            raise ValueError("token must not contain spaces")
        return v


class SyncRequest(BaseModel):
    sources: list[Literal["github", "gmail"]] = Field(default_factory=lambda: ["github", "gmail"], min_length=1)
    repos: list[str] | None = Field(default=None, max_length=20)
    days: int | None = Field(default=None, ge=1, le=365)
    gmail_query: str | None = Field(default=None, max_length=300)
    max_threads: int | None = Field(default=None, ge=1, le=200)

    @field_validator("repos")
    @classmethod
    def _repos(cls, v: list[str] | None) -> list[str] | None:
        if v and any(not REPO_RE.match(r) for r in v):
            raise ValueError("repositories must look like 'owner/name'")
        return v


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: str | None = Field(default=None, max_length=64)

    @field_validator("message")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("message must not be empty")
        return v


class SummaryRequest(BaseModel):
    kind: Literal["daily", "weekly", "development", "email", "combined"]
    days: int | None = Field(default=None, ge=1, le=90)
