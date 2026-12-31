"""Shared fixtures. Test doubles (fake embedder / MCP gateway / LLM) live ONLY in the test suite."""
from __future__ import annotations

import hashlib
import math
import re
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.container import build_container  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.core.errors import NotConnectedError  # noqa: E402
from app.main import create_app  # noqa: E402
from tests.data import FakeData  # noqa: E402


class FakeEmbedder:
    """Deterministic hashed bag-of-words embedder: texts sharing words are close in cosine space."""

    name = "fake:hashed-bow"
    dimension = 128

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dimension
        for tok in re.findall(r"[a-z0-9_]{3,}", text.lower()):
            v[int(hashlib.md5(tok.encode()).hexdigest(), 16) % self.dimension] += 1.0
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / norm for x in v]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)


class FakeSession:
    def __init__(self, gateway: "FakeGateway", server: str):
        self.gw, self.server = gateway, server

    async def list_tools(self) -> list[str]:
        return [t for (s, t) in self.gw.data if s == self.server]

    async def call(self, tool: str, **kwargs: Any) -> Any:
        self.gw.calls.append((self.server, tool, kwargs))
        if (self.server, tool) in self.gw.errors:
            err = self.gw.errors[(self.server, tool)]
            if isinstance(err, list):  # a sequence of failures, then success
                if err:
                    raise err.pop(0)
            else:
                raise err
        value = self.gw.data[(self.server, tool)]
        return value(**kwargs) if callable(value) else value


class FakeGateway:
    """Stand-in for McpGateway returning canned MCP tool output (shapes match the real servers)."""

    def __init__(self, connected: set[str] | None = None):
        self.data = {("github", k): v for k, v in FakeData.github().items()}
        self.data.update({("gmail", k): v for k, v in FakeData.gmail().items()})
        self.connected = set(connected if connected is not None else {"github", "gmail"})
        self.errors: dict[tuple[str, str], Any] = {}
        self.calls: list[tuple[str, str, dict]] = []
        self.tokens = None  # set to the container TokenStore so stored credentials count as connected

    def is_connected(self, server: str) -> bool:
        return server in self.connected or bool(self.tokens and self.tokens.get(server))

    @asynccontextmanager
    async def session(self, server: str, credentials: dict | None = None):
        if not self.is_connected(server) and not credentials:
            raise NotConnectedError(f"{server} is not connected.")
        yield FakeSession(self, server)

    async def call(self, server: str, tool: str, credentials: dict | None = None, **kwargs: Any) -> Any:
        async with self.session(server, credentials) as s:
            return await s.call(tool, **kwargs)


class FakeLLM:
    """Chat-model double: answers from the evidence block it is given, citing the first references."""

    def __init__(self, fail: int = 0, fabricate: bool = False):
        self.fail, self.fabricate, self.calls = fail, fabricate, 0
        self.last_prompt = ""

    async def ainvoke(self, messages: list[Any]) -> Any:
        last = messages[-1]
        text = last.content if hasattr(last, "content") else str(last[1])
        if text.lstrip().startswith("Split the user's"):  # planner refinement call: not counted
            return SimpleNamespace(content='{"queries": []}')
        self.calls += 1
        if self.fail > 0:
            self.fail -= 1
            import httpx
            import openai
            raise openai.APIConnectionError(request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"))
        self.last_prompt = text
        refs = re.findall(r"^\[(E\d+)\]", text, re.M)
        answer = f"Here is the verified summary [{refs[0]}]." if refs else "Nothing found."
        if self.fabricate:
            answer += " The fix landed in commit deadb33f9 and tracked as #999 [E77]."
        return SimpleNamespace(content=answer)


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(data_dir=tmp_path, retrieval_min_score=0.05, chunk_size=400, chunk_overlap=60,
                    llm_timeout_seconds=5, _env_file=None)


@pytest.fixture
def make_container(settings):
    def _make(*, gateway=None, llm=None, **overrides):
        s = settings.model_copy(update=overrides) if overrides else settings
        gw = gateway or FakeGateway()
        c = build_container(s, gateway=gw, embedder=FakeEmbedder(), qdrant_client=QdrantClient(":memory:"),
                            llm_factory=(lambda: llm) if llm else None)
        gw.tokens = c.tokens
        return c
    return _make


@pytest.fixture
def gateway() -> FakeGateway:
    return FakeGateway()


@pytest.fixture
def llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def container(make_container, gateway, llm):
    return make_container(gateway=gateway, llm=llm, openrouter_api_key="test-key")


@pytest.fixture
async def synced(container):
    """Container with GitHub + Gmail data synced through the real sync service (fake MCP transport)."""
    res = await container.sync.sync(["github", "gmail"])
    assert res["github"]["ok"] and res["gmail"]["ok"], res
    return container


@pytest.fixture
def client(container):
    with TestClient(create_app(container)) as c:
        yield c
