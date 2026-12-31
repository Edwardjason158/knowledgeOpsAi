"""MCP layer: real stdio client<->server protocol + GitHub server tool behaviour (HTTP mocked with respx)."""
from __future__ import annotations

import json

import httpx
import pytest
import respx

from app.core.config import Settings
from app.core.errors import (IntegrationAuthError, NotConnectedError, NotFoundError, PermissionDeniedError,
                             RateLimitError, UpstreamError)
from app.mcp.client import McpGateway
from app.mcp.servers import github_server as gh
from app.services.token_store import TokenStore

API = "https://api.github.com"


def call(fn, *args, **kwargs):
    return json.loads(fn(*args, **kwargs))


@pytest.fixture(autouse=True)
def token(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_testtokentesttokentesttoken")
    monkeypatch.setenv("GITHUB_API_URL", API)


# ---------------------------------------------------------------- in-process tool behaviour
@respx.mock
def test_list_issues_excludes_pull_requests_and_shapes_output():
    respx.get(f"{API}/repos/o/r/issues").mock(return_value=httpx.Response(200, json=[
        {"number": 1, "title": "Bug", "body": None, "state": "open", "user": {"login": "a"}, "labels": [{"name": "bug"}],
         "assignees": [], "comments": 2, "html_url": "u1", "created_at": "c", "updated_at": "u", "closed_at": None},
        {"number": 2, "title": "A PR", "state": "open", "pull_request": {"url": "x"}, "user": {"login": "a"}}]))
    out = call(gh.list_issues, "o/r")
    assert out["ok"] and [i["number"] for i in out["data"]] == [1]
    assert out["data"][0]["labels"] == ["bug"] and out["data"][0]["body"] == ""


@respx.mock
def test_pagination_collects_until_limit():
    page = lambda n: [{"login": f"u{n}-{i}", "contributions": i} for i in range(100)]  # noqa: E731
    route = respx.get(f"{API}/repos/o/r/contributors").mock(side_effect=[
        httpx.Response(200, json=page(1)), httpx.Response(200, json=page(2))])
    out = call(gh.list_contributors, "o/r", limit=150)
    assert len(out["data"]) == 150 and route.call_count == 2


@respx.mock
@pytest.mark.parametrize("response,code", [
    (httpx.Response(401, json={}), "auth_failed"),
    (httpx.Response(403, headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1"}, json={}), "rate_limited"),
    (httpx.Response(429, json={}), "rate_limited"),
    (httpx.Response(403, json={}), "permission_denied"),
    (httpx.Response(404, json={}), "not_found"),
    (httpx.Response(500, json={}), "upstream_error"),
])
def test_http_errors_map_to_structured_error_codes(response, code):
    respx.get(f"{API}/repos/o/r").mock(return_value=response)
    out = call(gh.get_repository, "o/r")
    assert out["ok"] is False and out["error"]["code"] == code and out["error"]["message"]


@respx.mock
def test_network_failure_is_structured():
    respx.get(f"{API}/user").mock(side_effect=httpx.ConnectError("boom"))
    assert call(gh.get_authenticated_user)["error"]["code"] == "upstream_error"


def test_missing_token_is_reported_not_crashed(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN")
    assert call(gh.get_authenticated_user)["error"]["code"] == "auth_failed"


@respx.mock
def test_repository_docs_decodes_base64_and_skips_missing():
    import base64
    respx.get(f"{API}/repos/o/r/contents/README.md").mock(return_value=httpx.Response(200, json={
        "encoding": "base64", "content": base64.b64encode(b"# Hello").decode(), "html_url": "http://x/README.md"}))
    respx.get(url__regex=rf"{API}/repos/o/r/contents/.*").mock(return_value=httpx.Response(404, json={}))
    out = call(gh.get_repository_docs, "o/r")
    assert [d["path"] for d in out["data"]] == ["README.md"] and out["data"][0]["content"] == "# Hello"


@respx.mock
def test_server_only_issues_get_requests_read_only():
    route = respx.route().mock(return_value=httpx.Response(200, json=[]))
    for fn, args in [(gh.list_branches, ("o/r",)), (gh.list_commits, ("o/r",)), (gh.list_pull_requests, ("o/r",))]:
        call(fn, *args)
    assert all(r.request.method == "GET" for r in route.calls)


# ---------------------------------------------------------------- real MCP over stdio
@pytest.fixture
def real_gateway(tmp_path):
    s = Settings(data_dir=tmp_path, github_token="ghp_testtokentesttokentesttoken",
                 github_api_url="http://127.0.0.1:9", google_client_id="id", google_client_secret="secret",
                 mcp_timeout_seconds=60, _env_file=None)
    return McpGateway(s, TokenStore(tmp_path))


@pytest.mark.slow
async def test_github_server_speaks_mcp_over_stdio(real_gateway):
    async with real_gateway.session("github") as session:
        tools = await session.list_tools()
        assert {"list_commits", "list_issues", "list_pull_requests", "list_repositories", "get_repository_docs",
                "list_branches", "list_contributors", "list_issue_comments"} <= set(tools)
        # no write tools are exposed
        assert not any(t.startswith(("create", "update", "delete", "close", "merge", "send")) for t in tools)
        with pytest.raises(UpstreamError):  # API URL points at a closed port -> structured error crosses MCP
            await session.call("get_authenticated_user")

@pytest.mark.slow
async def test_tool_error_escaping_the_session_keeps_its_type(real_gateway):
    """A structured tool error that propagates out of `gateway.call` must not be wrapped as a generic MCP failure."""
    with pytest.raises(UpstreamError):
        await real_gateway.call("github", "get_authenticated_user")




@pytest.mark.slow
async def test_gmail_server_lists_read_only_tools(real_gateway):
    async with real_gateway.session("gmail", credentials={"refresh_token": "r"}) as session:
        tools = await session.list_tools()
        assert {"get_profile", "list_threads", "get_thread", "fetch_threads", "search_messages"} <= set(tools)
        assert not any("send" in t or "delete" in t or "modify" in t for t in tools)


async def test_gateway_requires_credentials(tmp_path):
    gw = McpGateway(Settings(data_dir=tmp_path, github_token="", _env_file=None), TokenStore(tmp_path))
    assert not gw.is_connected("github") and not gw.is_connected("gmail")
    with pytest.raises(NotConnectedError):
        await gw.call("github", "get_authenticated_user")
    with pytest.raises(NotConnectedError):
        await gw.call("gmail", "get_profile")


def test_gateway_uses_stored_tokens_and_does_not_leak_other_secrets(tmp_path):
    tokens = TokenStore(tmp_path)
    tokens.set("github", {"token": "ghp_stored"})
    gw = McpGateway(Settings(data_dir=tmp_path, github_token="", openrouter_api_key="sk-secret", _env_file=None), tokens)
    env = gw.credentials_env("github")
    assert env["GITHUB_TOKEN"] == "ghp_stored" and "OPENROUTER_API_KEY" not in env


def test_token_store_encrypts_at_rest(tmp_path):
    ts = TokenStore(tmp_path)
    ts.set("github", {"token": "ghp_supersecretvalue"})
    assert b"supersecret" not in (tmp_path / "credentials.enc").read_bytes()
    assert TokenStore(tmp_path).get("github") == {"token": "ghp_supersecretvalue"}
    ts.delete("github")
    assert TokenStore(tmp_path).get("github") is None
