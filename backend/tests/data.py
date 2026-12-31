"""Sample payloads shaped exactly like the output of the GitHub / Gmail MCP server tools (test data only)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

REPO = "acme/webapp"
NOW = datetime.now(timezone.utc)


def ago(days: float) -> str:
    return (NOW - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def gh_repo() -> dict:
    return {"full_name": REPO, "description": "Customer web application", "url": f"https://github.com/{REPO}",
            "language": "Python", "private": False, "default_branch": "main", "stars": 3, "forks": 1,
            "open_issues_count": 3, "topics": ["web"], "pushed_at": ago(1), "updated_at": ago(1),
            "created_at": ago(200), "archived": False}


COMMIT_SHA = "abc1234def5678abc1234def5678abc1234def56"


def gh_commits() -> list[dict]:
    return [
        {"sha": COMMIT_SHA, "message": "Fix null session crash in auth middleware (#12)\n\nHandles expired sessions.",
         "author_name": "Dana Dev", "author_email": "dana@acme.com", "author_login": "dana",
         "date": ago(2), "url": f"https://github.com/{REPO}/commit/{COMMIT_SHA}"},
        {"sha": "fff0000aaa1111fff0000aaa1111fff0000aaa1", "message": "Update README badges",
         "author_name": "Sam Writer", "author_email": "sam@acme.com", "author_login": "sam",
         "date": ago(5), "url": f"https://github.com/{REPO}/commit/fff0000"},
    ]


def _issue(n: int, title: str, body: str, state: str, updated: float, labels=(), assignees=(), comments=0) -> dict:
    return {"number": n, "title": title, "body": body, "state": state, "state_reason": None, "author": "dana",
            "labels": list(labels), "assignees": list(assignees), "comments": comments, "created_at": ago(updated + 3),
            "updated_at": ago(updated), "closed_at": ago(updated) if state == "closed" else None,
            "url": f"https://github.com/{REPO}/issues/{n}", "milestone": None}


def gh_issues() -> list[dict]:
    return [
        _issue(12, "Login crashes on null session", "NullPointerException in auth middleware when the session "
               "token expires during checkout.", "open", 1, labels=["bug"], comments=1),
        _issue(7, "Add dark mode toggle", "Users asked for a theme switch in the settings screen.", "open", 30),
        _issue(5, "Upgrade database driver", "Move to the latest postgres driver release.", "closed", 4,
               assignees=["sam"]),
    ]


def gh_prs() -> list[dict]:
    return [{**_issue(13, "Fix null session crash", "Fixes #12 by guarding the session lookup.", "open", 1,
                      labels=["bug"]), "draft": False, "merged_at": None, "head": "fix/null-session", "base": "main",
             "requested_reviewers": ["sam"]}]


def gh_comments() -> list[dict]:
    return [{"author": "sam", "body": "Reproduced on staging, the token expiry path is not handled.",
             "created_at": ago(1), "url": f"https://github.com/{REPO}/issues/12#issuecomment-1"}]


def message(mid: str, tid: str, subject: str, sender: str, to: str, days: float, body: str) -> dict:
    return {"id": mid, "thread_id": tid, "subject": subject, "from": sender, "to": to, "cc": "",
            "date": ago(days), "labels": ["INBOX"], "snippet": body[:80], "body": body}


def gmail_threads() -> list[dict]:
    return [
        {"id": "thr0000000001", "subject": "Hotfix plan for login crash", "messages": [
            message("m1", "thr0000000001", "Hotfix plan for login crash", "Pat PM <pat@acme.com>",
                    "Dana Dev <dana@acme.com>", 2,
                    f"Hi Dana, customers hit the checkout crash described in https://github.com/{REPO}/issues/12 "
                    "yesterday. Can we get a fix out quickly?"),
            message("m2", "thr0000000001", "Re: Hotfix plan for login crash", "Dana Dev <dana@acme.com>",
                    "Pat PM <pat@acme.com>", 1,
                    "Yes. Commit abc1234 handles the expired session. We decided to ship the hotfix on Friday "
                    "after QA signs off."),
        ]},
        {"id": "thr0000000002", "subject": "Office party catering", "messages": [
            message("m3", "thr0000000002", "Office party catering", "Lee Ops <lee@acme.com>", "team@acme.com", 3,
                    "Please vote for the catering menu for the party on the 20th.")]},
        {"id": "thr0000000003", "subject": "Quarterly roadmap review", "messages": [
            message("m4", "thr0000000003", "Quarterly roadmap review", "Pat PM <pat@acme.com>", "team@acme.com", 6,
                    "We agreed to prioritise the dark mode toggle next quarter. Login was mentioned briefly.")]},
    ]


class FakeData:
    """Maps MCP tool names to canned output for FakeGateway."""

    @staticmethod
    def github() -> dict:
        return {
            "get_authenticated_user": {"login": "dana", "name": "Dana Dev", "url": "https://github.com/dana"},
            "list_repositories": [{**gh_repo()}],
            "get_repository": gh_repo(),
            "list_branches": [{"name": "main", "protected": True}, {"name": "fix/null-session", "protected": False}],
            "list_contributors": [{"login": "dana", "contributions": 40, "url": "https://github.com/dana"},
                                  {"login": "sam", "contributions": 12, "url": "https://github.com/sam"}],
            "get_repository_docs": [{"path": "README.md", "url": f"https://github.com/{REPO}/blob/main/README.md",
                                     "content": "# webapp\nCustomer web application. Run `make dev` to start."}],
            "list_commits": gh_commits(),
            "list_issues": lambda **kw: [i for i in gh_issues() if kw.get("state", "all") in ("all", i["state"])],
            "list_pull_requests": lambda **kw: [p for p in gh_prs() if kw.get("state", "all") in ("all", p["state"])],
            "list_issue_comments": gh_comments(),
        }

    @staticmethod
    def gmail() -> dict:
        return {
            "get_profile": {"email": "dana@acme.com", "messages_total": 10, "threads_total": 3},
            "fetch_threads": gmail_threads(),
            "list_threads": [{"id": t["id"], "snippet": ""} for t in gmail_threads()],
            "search_messages": [{k: v for k, v in m.items() if k != "body"} for t in gmail_threads() for m in t["messages"]],
        }
