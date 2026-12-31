"""Convert raw GitHub MCP tool output into NormalizedDocument objects."""
from __future__ import annotations

from typing import Any

from app.models.document import NormalizedDocument, parse_dt


def repository_doc(repo: dict, branches: list[dict], contributors: list[dict]) -> NormalizedDocument:
    name = repo["full_name"]
    lines = [
        f"Repository {name}",
        f"Description: {repo.get('description') or 'none'}",
        f"Primary language: {repo.get('language') or 'unknown'}; default branch: {repo.get('default_branch')}",
        f"Stars: {repo.get('stars')}; forks: {repo.get('forks')}; open issues+PRs: {repo.get('open_issues_count')}",
        f"Topics: {', '.join(repo.get('topics') or []) or 'none'}",
        f"Last push: {repo.get('pushed_at')}",
        "Branches: " + (", ".join(b["name"] for b in branches) or "n/a"),
        "Contributors: " + (", ".join(f"{c['login']} ({c['contributions']} commits)" for c in contributors) or "n/a"),
    ]
    return NormalizedDocument(
        doc_id=f"github:{name}:repository", source="github", doc_type="repository", title=name,
        content="\n".join(lines), timestamp=parse_dt(repo.get("pushed_at")), url=repo.get("url"),
        metadata={
            "repo": name, "language": repo.get("language"), "default_branch": repo.get("default_branch"),
            "private": repo.get("private"), "description": repo.get("description"),
            "branches": [b["name"] for b in branches], "contributors": contributors,
            "stars": repo.get("stars"), "open_issues_count": repo.get("open_issues_count"),
        },
    )


def documentation_docs(repo_name: str, repo_url: str | None, files: list[dict]) -> list[NormalizedDocument]:
    return [
        NormalizedDocument(
            doc_id=f"github:{repo_name}:doc:{f['path']}", source="github", doc_type="documentation",
            title=f"{repo_name} / {f['path']}", content=f["content"], timestamp=None,
            url=f.get("url") or repo_url, metadata={"repo": repo_name, "path": f["path"]},
        )
        for f in files if f.get("content", "").strip()
    ]


def commit_doc(repo_name: str, c: dict) -> NormalizedDocument:
    message = c.get("message", "").strip()
    title = message.splitlines()[0] if message else c["sha"][:7]
    author = c.get("author_name") or c.get("author_login") or "unknown"
    content = f"Commit {c['sha'][:7]} by {author} on {c.get('date')}\n\n{message}"
    return NormalizedDocument(
        doc_id=f"github:{repo_name}:commit:{c['sha']}", source="github", doc_type="commit", title=title[:200],
        content=content, timestamp=parse_dt(c.get("date")), url=c.get("url"),
        metadata={
            "repo": repo_name, "sha": c["sha"], "author": author, "author_login": c.get("author_login"),
            "author_email": c.get("author_email"), "state": "committed",
        },
    )


def _thread_text(item: dict, comments: list[dict]) -> str:
    parts = [
        f"#{item['number']} {item['title']}",
        f"State: {item['state']}; author: {item.get('author')}; labels: {', '.join(item.get('labels') or []) or 'none'};"
        f" assignees: {', '.join(item.get('assignees') or []) or 'none'}",
        f"Opened {item.get('created_at')}; last updated {item.get('updated_at')}; closed {item.get('closed_at') or 'no'}",
        "",
        (item.get("body") or "").strip() or "(no description)",
    ]
    for cm in comments:
        parts += ["", f"--- comment by {cm.get('author')} on {cm.get('created_at')} ---", (cm.get("body") or "").strip()]
    return "\n".join(parts)


def issue_doc(repo_name: str, i: dict, comments: list[dict] | None = None) -> NormalizedDocument:
    return NormalizedDocument(
        doc_id=f"github:{repo_name}:issue:{i['number']}", source="github", doc_type="issue",
        title=f"#{i['number']} {i['title']}", content=_thread_text(i, comments or []),
        timestamp=parse_dt(i.get("updated_at") or i.get("created_at")), url=i.get("url"),
        metadata={
            "repo": repo_name, "number": i["number"], "state": i["state"], "author": i.get("author"),
            "labels": i.get("labels", []), "assignees": i.get("assignees", []), "comments": i.get("comments", 0),
            "created_at": i.get("created_at"), "updated_at": i.get("updated_at"), "closed_at": i.get("closed_at"),
        },
    )


def pull_request_doc(repo_name: str, p: dict, comments: list[dict] | None = None) -> NormalizedDocument:
    merged = bool(p.get("merged_at"))
    state = "merged" if merged else p["state"]
    text = _thread_text(p, comments or [])
    text += f"\n\nBranches: {p.get('head')} -> {p.get('base')}; draft: {p.get('draft')}; merged: {merged}"
    return NormalizedDocument(
        doc_id=f"github:{repo_name}:pr:{p['number']}", source="github", doc_type="pull_request",
        title=f"PR #{p['number']} {p['title']}", content=text,
        timestamp=parse_dt(p.get("updated_at") or p.get("created_at")), url=p.get("url"),
        metadata={
            "repo": repo_name, "number": p["number"], "state": state, "author": p.get("author"),
            "labels": p.get("labels", []), "head": p.get("head"), "base": p.get("base"), "draft": p.get("draft"),
            "merged_at": p.get("merged_at"), "created_at": p.get("created_at"), "updated_at": p.get("updated_at"),
            "closed_at": p.get("closed_at"),
        },
    )


def normalize_repository_bundle(bundle: dict[str, Any]) -> list[NormalizedDocument]:
    """bundle: repo, branches, contributors, docs, commits, issues, pull_requests, comments{number: [..]}."""
    repo = bundle["repo"]
    name = repo["full_name"]
    comments = bundle.get("comments", {})
    docs = [repository_doc(repo, bundle.get("branches", []), bundle.get("contributors", []))]
    docs += documentation_docs(name, repo.get("url"), bundle.get("docs", []))
    docs += [commit_doc(name, c) for c in bundle.get("commits", [])]
    docs += [issue_doc(name, i, comments.get(i["number"])) for i in bundle.get("issues", [])]
    docs += [pull_request_doc(name, p, comments.get(p["number"])) for p in bundle.get("pull_requests", [])]
    return docs
