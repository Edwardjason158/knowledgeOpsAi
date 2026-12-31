"""FastAPI endpoints: validation, authentication, error handling, data flows."""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient

from app.core.errors import IntegrationAuthError, PermissionDeniedError, RateLimitError, UpstreamError
from app.main import create_app
from tests.conftest import FakeGateway, FakeLLM
from tests.data import REPO


def wait_sync(client, timeout=20):
    deadline = time.time() + timeout
    while time.time() < deadline:
        st = client.get("/api/knowledge/status").json()
        if not st["sync"]["running"]:
            return st
        time.sleep(0.05)
    raise AssertionError("sync did not finish")


@pytest.fixture
def disconnected(make_container):
    c = make_container(gateway=FakeGateway(connected=set()), llm=FakeLLM(), openrouter_api_key="k")
    with TestClient(create_app(c)) as client:
        yield client, c


# ------------------------------------------------------------------ basics
def test_health_and_swagger_docs(client):
    h = client.get("/api/health").json()
    assert h["status"] == "ok" and h["vector_store"]["ok"] and h["embedding_model"]
    assert client.get("/docs").status_code == 200
    paths = client.get("/openapi.json").json()["paths"]
    for p in ["/api/auth/status", "/api/auth/github/connect", "/api/auth/gmail/connect", "/api/github/repositories",
              "/api/github/commits", "/api/github/issues", "/api/github/pull-requests", "/api/gmail/messages",
              "/api/gmail/threads", "/api/gmail/summary", "/api/knowledge/sync", "/api/knowledge/status",
              "/api/knowledge/search", "/api/chat", "/api/chat/history", "/api/analytics/overview",
              "/api/analytics/activity", "/api/agents/status", "/api/agents/activity"]:
        assert p in paths, p


def test_api_token_protects_endpoints(make_container):
    c = make_container(api_auth_token="s3cret-app-token")
    with TestClient(create_app(c)) as client:
        assert client.get("/api/health").status_code == 200
        r = client.get("/api/auth/status")
        assert r.status_code == 401 and r.json()["error"]["code"] == "http_error"
        assert client.get("/api/auth/status", headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert client.get("/api/auth/status", headers={"Authorization": "Bearer s3cret-app-token"}).status_code == 200
        assert client.post("/api/chat", json={"message": "hi"}).status_code == 401
        # OAuth redirect target must stay reachable without the bearer token (browser navigation)
        assert client.get("/api/auth/gmail/callback", follow_redirects=False).status_code in (302, 307)


def test_unknown_internal_errors_do_not_leak_details(container):
    app = create_app(container)

    @app.get("/api/boom")
    async def boom():
        raise RuntimeError("secret internals ghp_abcdefghijklmnopqrstuvwxyz")

    r = TestClient(app, raise_server_exceptions=False).get("/api/boom")
    assert r.status_code == 500 and "secret" not in r.text and r.json()["error"]["code"] == "internal_error"


# ------------------------------------------------------------------ authentication
def test_status_when_nothing_connected(disconnected):
    client, _ = disconnected
    st = client.get("/api/auth/status").json()
    for p in ("github", "gmail"):
        assert st[p]["connected"] is False and st[p]["account"] is None and st[p]["data_sources"]
    assert st["gmail"]["configured"] is False


def test_github_connect_validates_stores_and_disconnect_removes_data(disconnected):
    client, c = disconnected
    assert client.post("/api/auth/github/connect", json={"token": "short"}).status_code == 422
    assert client.post("/api/auth/github/connect", json={}).json()["error"]["code"] == "validation_error"
    r = client.post("/api/auth/github/connect", json={"token": "ghp_" + "a" * 36})
    assert r.status_code == 200 and r.json()["connected"] and r.json()["account"]["login"] == "dana"
    assert c.tokens.get("github")["token"].startswith("ghp_")
    assert "ghp_" not in r.text  # token is never echoed back
    client.post("/api/knowledge/sync", json={"sources": ["github"]})
    wait_sync(client)
    assert c.db.count_documents(source="github") > 0 and c.store.count("github") > 0
    d = client.delete("/api/auth/github").json()
    assert d["connected"] is False and d["documents_removed"] > 0
    assert c.tokens.get("github") is None and c.db.count_documents(source="github") == 0 and c.store.count("github") == 0


def test_github_connect_rejects_bad_token_without_storing_it(disconnected):
    client, c = disconnected
    c.gateway.errors[("github", "get_authenticated_user")] = IntegrationAuthError("GitHub rejected the access token")
    r = client.post("/api/auth/github/connect", json={"token": "ghp_" + "b" * 36})
    assert r.status_code == 401 and r.json()["error"]["code"] == "auth_failed"
    assert c.tokens.get("github") is None


def test_gmail_connect_requires_google_configuration(disconnected):
    client, _ = disconnected
    r = client.post("/api/auth/gmail/connect")
    assert r.status_code == 400 and r.json()["error"]["code"] == "gmail_not_configured"


def test_gmail_oauth_url_is_read_only_offline_with_pkce(make_container):
    c = make_container(google_client_id="cid.apps.googleusercontent.com", google_client_secret="sec")
    with TestClient(create_app(c)) as client:
        url = client.post("/api/auth/gmail/connect").json()["authorization_url"]
        assert url.startswith("https://accounts.google.com/o/oauth2/auth?")
        for part in ("client_id=cid.apps.googleusercontent.com", "gmail.readonly", "access_type=offline",
                     "code_challenge=", "state=", "redirect_uri="):
            assert part in url
        assert "gmail.send" not in url and "gmail.modify" not in url
        assert "sec" not in url.replace("secret", "")  # client secret never goes to the browser
        bad = client.get("/api/auth/gmail/callback?code=abc&state=forged", follow_redirects=False)
        assert bad.status_code in (302, 307) and "gmail=error" in bad.headers["location"]
        denied = client.get("/api/auth/gmail/callback?error=access_denied", follow_redirects=False)
        assert "gmail=error" in denied.headers["location"]


def test_verify_detects_revoked_gmail_authorisation(disconnected):
    client, c = disconnected
    c.tokens.set("gmail", {"refresh_token": "r", "account": {"email": "dana@acme.com"}})
    assert client.get("/api/auth/status").json()["gmail"]["account"]["email"] == "dana@acme.com"
    c.gateway.errors[("gmail", "get_profile")] = IntegrationAuthError("Gmail authorisation expired or was revoked")
    st = client.get("/api/auth/status?verify=true").json()["gmail"]
    assert st["needs_reauth"] and "revoked" in st["last_error"]


# ------------------------------------------------------------------ GitHub / Gmail live endpoints
def test_github_endpoints_filters_and_validation(synced):
    with TestClient(create_app(synced)) as client:
        repos = client.get("/api/github/repositories").json()["items"]
        assert repos[0]["full_name"] == REPO and repos[0]["synced"] is True
        commits = client.get(f"/api/github/commits?repo={REPO}&since=2026-01-01&limit=5").json()["items"]
        assert [c["author_login"] for c in commits] == ["dana", "sam"] and commits[0]["repo"] == REPO
        call = [x for x in synced.gateway.calls if x[1] == "list_commits"][-1][2]
        assert call["since"] == "2026-01-01T00:00:00Z" and call["limit"] == 5
        issues = client.get("/api/github/issues?state=open").json()["items"]
        assert {i["number"] for i in issues} == {12, 7}
        assert [p["number"] for p in client.get("/api/github/pull-requests?state=open").json()["items"]] == [13]
        contrib = client.get("/api/github/contributors").json()["items"]
        assert contrib[0] == {"login": "dana", "url": "https://github.com/dana", "contributions": 40, "repos": [REPO]}
        assert client.get("/api/github/issues?state=bogus").status_code == 422
        assert client.get("/api/github/commits?repo=not-a-repo").status_code == 422
        bad = client.get("/api/github/commits?since=yesterday")
        assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_date"


@pytest.mark.parametrize("exc,status,code", [
    (RateLimitError("GitHub API rate limit reached"), 429, "rate_limited"),
    (IntegrationAuthError("token expired"), 401, "auth_failed"),
    (PermissionDeniedError("no access"), 403, "permission_denied"),
    (UpstreamError("network error"), 502, "upstream_error"),
])
def test_upstream_errors_become_clear_http_errors(client, gateway, exc, status, code):
    gateway.errors[("github", "list_commits")] = exc
    r = client.get(f"/api/github/commits?repo={REPO}")
    assert r.status_code == status and r.json()["error"]["code"] == code and r.json()["error"]["message"]


def test_github_endpoint_when_not_connected_is_409(disconnected):
    client, _ = disconnected
    r = client.get("/api/github/repositories")
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_connected"


def test_gmail_endpoints(client):
    threads = client.get("/api/gmail/threads?q=newer_than:30d&limit=10").json()["items"]
    first = threads[0]
    assert first["subject"] == "Hotfix plan for login crash" and first["message_count"] == 2
    assert first["url"].startswith("https://mail.google.com/") and "dana@acme.com" in first["participants"]
    msgs = client.get("/api/gmail/messages").json()["items"]
    assert msgs[0]["subject"] and msgs[0]["from_address"].endswith("@acme.com") and "body" not in msgs[0]
    assert client.get("/api/gmail/threads?limit=999").status_code == 422


async def test_gmail_summary_lists_decisions(synced):
    with TestClient(create_app(synced)) as client:
        s = client.get("/api/gmail/summary?days=7").json()
        assert s["kind"] == "email" and s["answer"] and s["sources"]
        assert all(src["source"] == "gmail" for src in s["sources"])
        assert any(f["kind"] == "decision" for f in s["findings"])


# ------------------------------------------------------------------ knowledge base
def test_sync_search_documents_reset(client, container):
    assert client.get("/api/analytics/overview").json()["has_data"] is False
    r = client.post("/api/knowledge/sync", json={"sources": ["github", "gmail"], "days": 30})
    assert r.status_code == 202 and r.json()["started"] is True
    st = wait_sync(client)
    res = st["sync"]["results"]
    assert res["github"]["ok"] and res["gmail"]["ok"] and res["github"]["repositories"] == [REPO]
    assert st["sources"]["github"]["state"]["last_success_at"] and st["vector_store"]["points"] > 0
    assert st["by_type"]["commit"] == 2 and st["by_type"]["email_thread"] == 3 and st["embedding_model"]
    # GitHub items are fetched without losing old open issues (open + recently closed)
    kw = [c[2] for c in container.gateway.calls if c[1] == "list_issues"]
    assert {"state": "open", "limit": 100}.items() <= kw[0].items() and kw[1]["state"] == "closed" and kw[1]["since"]

    s = client.get("/api/knowledge/search?q=login crash session&source=github&days=30").json()
    assert s["count"] >= 1 and all(i["source"] == "github" for i in s["items"]) and s["items"][0]["ref"] == "S1"
    assert client.get("/api/knowledge/search?q=x").status_code == 422
    docs = client.get("/api/knowledge/documents?source=github&doc_type=issue&state=open").json()
    assert docs["total"] == 2 and {d["title"] for d in docs["items"]} == {"#12 Login crashes on null session", "#7 Add dark mode toggle"}
    detail = client.get("/api/knowledge/documents/detail", params={"doc_id": docs["items"][0]["doc_id"]}).json()
    assert detail["content"] and detail["url"]
    assert client.get("/api/knowledge/documents/detail?doc_id=nope").status_code == 404
    assert client.post("/api/knowledge/reset").json() == {"reset": True}
    assert client.get("/api/knowledge/status").json()["by_type"]["commit"] == 0


def test_sync_reports_partial_failures_and_auth_errors(client, gateway, container):
    gateway.errors[("github", "list_branches")] = IntegrationAuthError("GitHub rejected the access token")
    client.post("/api/knowledge/sync", json={"sources": ["github", "gmail"]})
    res = wait_sync(client)["sync"]["results"]
    assert res["github"]["ok"] is False and res["github"]["code"] == "auth_failed"
    assert res["gmail"]["ok"] is True  # one failing source does not stop the other
    state = container.db.get_sync_state("github")
    assert state["last_error"] and state["last_success_at"] is None
    assert client.get("/api/auth/status").json()["github"]["last_error"]


def test_sync_request_validation(client):
    assert client.post("/api/knowledge/sync", json={"sources": ["slack"]}).status_code == 422
    assert client.post("/api/knowledge/sync", json={"repos": ["bad repo"]}).status_code == 422
    assert client.post("/api/knowledge/sync", json={"days": 0}).status_code == 422


def test_sync_of_disconnected_source_is_reported_not_faked(disconnected):
    client, c = disconnected
    client.post("/api/knowledge/sync", json={"sources": ["github"]})
    res = wait_sync(client)["sync"]["results"]["github"]
    assert res["ok"] is False and "not connected" in res["error"] and c.db.count_documents() == 0


def test_search_reports_embedding_failure_clearly(container):
    from app.core.errors import EmbeddingError

    def broken(_):
        raise EmbeddingError("Embedding generation failed: OSError")
    container.embedder.embed_query = broken
    with TestClient(create_app(container)) as client:
        r = client.get("/api/knowledge/search?q=anything")
        assert r.status_code == 503 and r.json()["error"]["code"] == "embedding_failed"


# ------------------------------------------------------------------ chat, summaries, analytics, agents
async def test_chat_endpoint_returns_answer_sources_and_persists_history(synced):
    with TestClient(create_app(synced)) as client:
        assert client.post("/api/chat", json={"message": ""}).status_code == 422
        assert client.post("/api/chat", json={"message": "x" * 3000}).status_code == 422
        r = client.post("/api/chat", json={"message": "Give me a combined summary of GitHub and Gmail project activities"})
        assert r.status_code == 200
        body = r.json()
        assert body["answer"] and body["session_id"] and {s["source"] for s in body["sources"]} == {"github", "gmail"}
        s0 = body["sources"][0]
        assert {"title", "excerpt", "timestamp", "url", "doc_id", "verified", "ref"} <= set(s0)
        h = client.get("/api/chat/history", params={"session_id": body["session_id"]}).json()
        assert [m["role"] for m in h["messages"]] == ["user", "assistant"]
        assert client.get("/api/chat/history").json()["session_id"] == body["session_id"]
        ev = client.get("/api/evidence").json()["items"]
        assert ev and ev[0]["sources"]
        assert client.delete("/api/chat/history").json() == {"cleared": True}
        assert client.get("/api/chat/history").json()["messages"] == []


async def test_summaries_for_every_kind(synced):
    with TestClient(create_app(synced)) as client:
        for kind in ("daily", "weekly", "development", "email", "combined"):
            r = client.post("/api/summaries", json={"kind": kind, "days": 30 if kind == "daily" else None})
            assert r.status_code == 200, (kind, r.text)
            body = r.json()
            assert body["kind"] == kind and body["title"] and body["answer"]
        assert client.post("/api/summaries", json={"kind": "yearly"}).status_code == 422
        dev = client.post("/api/summaries", json={"kind": "development"}).json()
        assert {s["source"] for s in dev["sources"]} == {"github"}


async def test_analytics_numbers_come_from_stored_data(synced):
    with TestClient(create_app(synced)) as client:
        o = client.get("/api/analytics/overview").json()
        assert o["has_data"] and o["totals"] == {
            "repositories": 1, "commits": 2, "open_issues": 2, "issues": 3, "pull_requests": 1,
            "open_pull_requests": 1, "email_threads": 3, "emails": 4}
        assert o["latest_updates"] and o["recent_discussions"][0]["title"] and o["sync"]["github"]["last_success_at"]
        a = client.get("/api/analytics/activity?days=14").json()
        assert len(a["timeline"]) == 15 and sum(d["commits"] for d in a["timeline"]) == 2
        assert sum(d["emails"] for d in a["timeline"]) == 3
        assert {c["name"] for c in a["contributors"]} == {"Dana Dev", "Sam Writer"}
        assert {s["state"]: s["count"] for s in a["issue_states"]} == {"open": 2, "closed": 1}


async def test_agent_endpoints_report_real_runs(synced):
    with TestClient(create_app(synced)) as client:
        before = client.get("/api/agents/status").json()
        assert {a["name"] for a in before["agents"]} == {"planner", "retrieval", "analysis", "workflow", "verification", "generation"}
        assert all(a["runs"] == 0 for a in before["agents"])
        client.post("/api/chat", json={"message": "What are the unresolved issues?"})
        after = client.get("/api/agents/status").json()
        assert all(a["runs"] >= 1 and a["last"]["status"] == "ok" for a in after["agents"])
        runs = client.get("/api/agents/activity").json()["items"]
        assert runs[0]["question"] == "What are the unresolved issues?" and runs[0]["status"] == "completed"
        assert [e["agent"] for e in runs[0]["trace"]][0] == "planner" and runs[0]["plan"]["intent"] == "issues"
