"""GitHub MCP server (read-only), speaking MCP over stdio.

Credentials come from the environment of the spawned process:
    GITHUB_TOKEN     fine-grained / classic PAT with read-only access
    GITHUB_API_URL   defaults to https://api.github.com
Run:  python -m app.mcp.servers.github_server
"""
from __future__ import annotations

import base64
import os
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer

from app.mcp.servers.common import ToolError, configure_server_logging, envelope

mcp = MCPServer("knowledgeops-github", instructions="Read-only GitHub access: repositories, commits, issues, PRs.")

DOC_FILES = ["README.md", "CONTRIBUTING.md", "CHANGELOG.md", "docs/README.md"]
MAX_DOC_CHARS = 12000


def _client() -> httpx.Client:
    token = os.environ.get("GITHUB_TOKEN", "")
    if not token:
        raise ToolError("auth_failed", "GitHub is not connected: no access token provided.")
    return httpx.Client(
        base_url=os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/"),
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "KnowledgeOps-AI",
        },
        timeout=30.0,
    )


def _check(resp: httpx.Response) -> None:
    if resp.status_code < 400:
        return
    remaining = resp.headers.get("x-ratelimit-remaining")
    if resp.status_code == 401:
        raise ToolError("auth_failed", "GitHub rejected the access token (invalid, expired or revoked).")
    if resp.status_code == 429 or (resp.status_code == 403 and remaining == "0"):
        reset = resp.headers.get("x-ratelimit-reset", "unknown")
        raise ToolError("rate_limited", f"GitHub API rate limit reached (resets at epoch {reset}).")
    if resp.status_code == 403:
        raise ToolError("permission_denied", "The GitHub token lacks permission for this resource.")
    if resp.status_code == 404:
        raise ToolError("not_found", "GitHub resource not found (or the token cannot see it).")
    raise ToolError("upstream_error", f"GitHub API error {resp.status_code}.")


def _get(c: httpx.Client, path: str, **params: Any) -> Any:
    try:
        resp = c.get(path, params={k: v for k, v in params.items() if v is not None})
    except httpx.HTTPError as exc:
        raise ToolError("upstream_error", f"Network error talking to GitHub: {type(exc).__name__}") from exc
    _check(resp)
    return resp.json()


def _paged(c: httpx.Client, path: str, limit: int, **params: Any) -> list[Any]:
    out: list[Any] = []
    page = 1
    per_page = max(1, min(100, limit))
    while len(out) < limit:
        data = _get(c, path, per_page=per_page, page=page, **params)
        if not isinstance(data, list) or not data:
            break
        out.extend(data)
        if len(data) < per_page:
            break
        page += 1
    return out[:limit]


def _user(u: dict | None) -> dict | None:
    return {"login": u.get("login"), "url": u.get("html_url")} if u else None


@mcp.tool()
@envelope
def get_authenticated_user() -> dict:
    """Return the account the configured token belongs to."""
    with _client() as c:
        u = _get(c, "/user")
        return {"login": u["login"], "name": u.get("name"), "url": u.get("html_url"), "avatar_url": u.get("avatar_url")}


@mcp.tool()
@envelope
def list_repositories(limit: int = 30) -> list[dict]:
    """List repositories the token can access, most recently pushed first."""
    with _client() as c:
        repos = _paged(c, "/user/repos", limit, sort="pushed", affiliation="owner,collaborator,organization_member")
        return [_repo(r) for r in repos]


def _repo(r: dict) -> dict:
    return {
        "full_name": r["full_name"], "description": r.get("description"), "url": r.get("html_url"),
        "language": r.get("language"), "private": r.get("private"), "default_branch": r.get("default_branch"),
        "stars": r.get("stargazers_count"), "forks": r.get("forks_count"), "open_issues_count": r.get("open_issues_count"),
        "topics": r.get("topics", []), "pushed_at": r.get("pushed_at"), "updated_at": r.get("updated_at"),
        "created_at": r.get("created_at"), "archived": r.get("archived"),
    }


@mcp.tool()
@envelope
def get_repository(full_name: str) -> dict:
    """Repository details by 'owner/name'."""
    with _client() as c:
        return _repo(_get(c, f"/repos/{full_name}"))


@mcp.tool()
@envelope
def list_branches(full_name: str, limit: int = 30) -> list[dict]:
    """Branches of a repository."""
    with _client() as c:
        return [{"name": b["name"], "protected": b.get("protected")} for b in _paged(c, f"/repos/{full_name}/branches", limit)]


@mcp.tool()
@envelope
def list_commits(full_name: str, since: str | None = None, until: str | None = None,
                 branch: str | None = None, limit: int = 50) -> list[dict]:
    """Commit history (ISO-8601 since/until, optional branch)."""
    with _client() as c:
        commits = _paged(c, f"/repos/{full_name}/commits", limit, since=since, until=until, sha=branch)
        out = []
        for cm in commits:
            info = cm.get("commit", {})
            author = info.get("author") or {}
            out.append({
                "sha": cm["sha"], "message": info.get("message", ""), "author_name": author.get("name"),
                "author_email": author.get("email"), "author_login": (cm.get("author") or {}).get("login"),
                "date": author.get("date"), "url": cm.get("html_url"),
            })
        return out


def _issue(i: dict) -> dict:
    return {
        "number": i["number"], "title": i["title"], "body": i.get("body") or "", "state": i["state"],
        "state_reason": i.get("state_reason"), "author": (i.get("user") or {}).get("login"),
        "labels": [lbl["name"] for lbl in i.get("labels", []) if isinstance(lbl, dict)],
        "assignees": [a["login"] for a in i.get("assignees", [])], "comments": i.get("comments", 0),
        "created_at": i.get("created_at"), "updated_at": i.get("updated_at"), "closed_at": i.get("closed_at"),
        "url": i.get("html_url"), "milestone": (i.get("milestone") or {}).get("title"),
    }


@mcp.tool()
@envelope
def list_issues(full_name: str, state: str = "all", since: str | None = None, limit: int = 50) -> list[dict]:
    """Issues (pull requests excluded). state: open | closed | all."""
    with _client() as c:
        raw = _paged(c, f"/repos/{full_name}/issues", limit * 2, state=state, since=since, sort="updated", direction="desc")
        return [_issue(i) for i in raw if "pull_request" not in i][:limit]


@mcp.tool()
@envelope
def list_pull_requests(full_name: str, state: str = "all", limit: int = 50) -> list[dict]:
    """Pull requests with status. state: open | closed | all."""
    with _client() as c:
        raw = _paged(c, f"/repos/{full_name}/pulls", limit, state=state, sort="updated", direction="desc")
        return [{
            **_issue(p), "draft": p.get("draft"), "merged_at": p.get("merged_at"),
            "head": (p.get("head") or {}).get("ref"), "base": (p.get("base") or {}).get("ref"),
            "requested_reviewers": [r["login"] for r in p.get("requested_reviewers", [])],
        } for p in raw]


@mcp.tool()
@envelope
def list_issue_comments(full_name: str, number: int, limit: int = 20) -> list[dict]:
    """Comments on an issue or pull request."""
    with _client() as c:
        return [{
            "author": (cm.get("user") or {}).get("login"), "body": cm.get("body") or "",
            "created_at": cm.get("created_at"), "url": cm.get("html_url"),
        } for cm in _paged(c, f"/repos/{full_name}/issues/{number}/comments", limit)]


@mcp.tool()
@envelope
def list_contributors(full_name: str, limit: int = 20) -> list[dict]:
    """Contributors with commit counts."""
    with _client() as c:
        return [{"login": u.get("login"), "contributions": u.get("contributions"), "url": u.get("html_url")}
                for u in _paged(c, f"/repos/{full_name}/contributors", limit)]


@mcp.tool()
@envelope
def get_repository_docs(full_name: str) -> list[dict]:
    """README and common project documentation files (truncated)."""
    docs: list[dict] = []
    with _client() as c:
        for path in DOC_FILES:
            try:
                resp = c.get(f"/repos/{full_name}/contents/{path}")
            except httpx.HTTPError as exc:
                raise ToolError("upstream_error", f"Network error talking to GitHub: {type(exc).__name__}") from exc
            if resp.status_code == 404:
                continue
            _check(resp)
            data = resp.json()
            if isinstance(data, dict) and data.get("encoding") == "base64":
                text = base64.b64decode(data["content"]).decode("utf-8", errors="replace")
                docs.append({"path": path, "url": data.get("html_url"), "content": text[:MAX_DOC_CHARS]})
        return docs


if __name__ == "__main__":
    configure_server_logging()
    mcp.run("stdio")
