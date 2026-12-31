"""End-to-end workflow through the HTTP API (the 11 steps of the specification).

External services are replaced by test doubles ONLY here in the test suite: the MCP transport returns canned
data shaped like the real servers' output, the embedder is deterministic and the LLM is a stub. Everything
else (sync, normalisation, chunking, Qdrant, LangGraph agents, verification, API) is the real code.
"""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import FakeGateway, FakeLLM


def _wait_sync(client, timeout=20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        st = client.get("/api/knowledge/status").json()
        if not st["sync"]["running"]:
            return st
        time.sleep(0.05)
    raise AssertionError("sync did not finish")


@pytest.fixture
def flow(make_container):
    c = make_container(gateway=FakeGateway(connected=set()), llm=FakeLLM(), openrouter_api_key="k")
    with TestClient(create_app(c)) as client:
        yield client, c


def test_complete_workflow(flow):
    client, c = flow

    # 1. connect GitHub (token validated through the GitHub MCP server, stored encrypted)
    r = client.post("/api/auth/github/connect", json={"token": "ghp_" + "a" * 36})
    assert r.status_code == 200 and r.json()["connected"]

    # 2. connect Gmail (the browser OAuth consent cannot run offline, so the stored result of it is simulated)
    c.tokens.set("gmail", {"refresh_token": "r", "account": {"email": "dana@acme.com"}})
    status = client.get("/api/auth/status").json()
    assert status["github"]["connected"] and status["gmail"]["connected"]

    # 3-6. retrieve from both platforms, normalise, embed and store in the vector database
    assert client.get("/api/analytics/overview").json()["has_data"] is False
    assert client.post("/api/knowledge/sync", json={"sources": ["github", "gmail"]}).status_code == 202
    st = _wait_sync(client)
    assert st["sync"]["results"]["github"]["ok"] and st["sync"]["results"]["gmail"]["ok"]
    assert st["sources"]["github"]["documents"] > 0 and st["sources"]["gmail"]["documents"] > 0
    assert c.store.count("github") > 0 and c.store.count("gmail") > 0
    hits = client.get("/api/knowledge/search", params={"q": "login crash", "source": "gmail"}).json()["items"]
    assert hits and all(h["source"] == "gmail" for h in hits)

    # 7-10. natural-language query -> retrieval -> agents -> answer
    r = client.post("/api/chat", json={"message": "Are there any emails related to the open GitHub issues?"})
    assert r.status_code == 200
    body = r.json()
    assert body["answer"] and body["grounded"] is True and not body["degraded"]
    steps = [t["agent"] for t in body["trace"]]
    assert steps[0] == "planner" and "retrieval" in steps and "analysis" in steps
    assert steps.count("verification") == 2 and "generation" in steps

    # 11. answer with supporting evidence, including a verified GitHub <-> Gmail relationship
    assert {s["source"] for s in body["sources"]} == {"github", "gmail"}
    cited = [s for s in body["sources"] if s["cited"]]
    assert cited and all(s["verified"] and s["url"] and s["excerpt"] for s in cited)
    rel = [f for f in body["findings"] if f["kind"] == "relationship"]
    assert rel and all(f["status"] == "verified" for f in rel)
    assert any(f["level"] == "explicit" for f in rel)

    # dashboards reflect the same stored data and the run is recorded
    o = client.get("/api/analytics/overview").json()
    assert o["totals"]["repositories"] == 1 and o["totals"]["email_threads"] == 3
    assert client.get("/api/agents/activity").json()["items"][0]["question"].startswith("Are there any emails")
    assert client.get("/api/evidence").json()["items"]

    # disconnecting removes the integration's stored data
    d = client.delete("/api/auth/gmail").json()
    assert d["connected"] is False and c.store.count("gmail") == 0 and c.db.count_documents(source="gmail") == 0
