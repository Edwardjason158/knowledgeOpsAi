"""Dashboard statistics computed only from documents that were actually retrieved and stored."""
from __future__ import annotations

import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from app.models.document import NormalizedDocument
from app.services.db import Database

ACTIVITY_TYPES = ["commit", "issue", "pull_request"]


def _brief(d: NormalizedDocument) -> dict[str, Any]:
    return {"doc_id": d.doc_id, "source": d.source, "doc_type": d.doc_type, "title": d.title,
            "timestamp": d.timestamp.isoformat() if d.timestamp else None, "url": d.url,
            "repo": d.repo, "state": d.state, "author": d.metadata.get("author"),
            "senders": d.metadata.get("senders"), "message_count": d.metadata.get("message_count")}


class AnalyticsService:
    def __init__(self, db: Database):
        self._db = db

    def overview(self) -> dict[str, Any]:
        db = self._db
        threads = db.list_documents(source="gmail", doc_types=["email_thread"], limit=5000)
        gh_recent = db.list_documents(source="github", doc_types=ACTIVITY_TYPES, limit=8)
        updates = sorted(
            [*db.list_documents(source="github", doc_types=ACTIVITY_TYPES, limit=6), *threads[:6]],
            key=lambda d: d.ts, reverse=True)[:8]
        total = db.count_documents()
        return {
            "has_data": total > 0,
            "totals": {
                "repositories": db.count_documents(doc_types=["repository"]),
                "commits": db.count_documents(doc_types=["commit"]),
                "open_issues": db.count_documents(doc_types=["issue"], state="open"),
                "issues": db.count_documents(doc_types=["issue"]),
                "pull_requests": db.count_documents(doc_types=["pull_request"]),
                "open_pull_requests": db.count_documents(doc_types=["pull_request"], state="open"),
                "email_threads": len(threads),
                "emails": sum(int(t.metadata.get("message_count", 1)) for t in threads),
            },
            "recent_activity": [_brief(d) for d in gh_recent],
            "recent_discussions": [_brief(d) for d in threads[:6]],
            "latest_updates": [_brief(d) for d in updates],
            "sync": {s: db.get_sync_state(s) for s in ("github", "gmail")},
        }

    def activity(self, days: int = 30) -> dict[str, Any]:
        since = datetime.now(timezone.utc) - timedelta(days=days)
        docs = self._db.list_documents(since_ts=int(since.timestamp()), limit=20000)
        buckets: dict[str, Counter] = defaultdict(Counter)
        contributors: Counter = Counter()
        issue_states: Counter = Counter()
        pr_states: Counter = Counter()
        for d in docs:
            if d.doc_type in ("repository", "documentation") or not d.timestamp:
                continue
            day = d.timestamp.astimezone(timezone.utc).strftime("%Y-%m-%d")
            key = {"email_thread": "emails", "pull_request": "pull_requests"}.get(d.doc_type, d.doc_type + "s")
            buckets[day][key] += 1
            if d.doc_type == "commit":
                contributors[d.metadata.get("author", "unknown")] += 1
        for d in self._db.list_documents(doc_types=["issue"], limit=20000):
            issue_states[d.state or "unknown"] += 1
        for d in self._db.list_documents(doc_types=["pull_request"], limit=20000):
            pr_states[d.state or "unknown"] += 1
        timeline = []
        for i in range(days, -1, -1):
            day = (datetime.now(timezone.utc) - timedelta(days=i)).strftime("%Y-%m-%d")
            c = buckets.get(day, Counter())
            timeline.append({"date": day, "commits": c["commits"], "issues": c["issues"],
                             "pull_requests": c["pull_requests"], "emails": c["emails"]})
        return {
            "days": days, "timeline": timeline,
            "contributors": [{"name": n, "commits": c} for n, c in contributors.most_common(8)],
            "issue_states": [{"state": k, "count": v} for k, v in issue_states.items()],
            "pull_request_states": [{"state": k, "count": v} for k, v in pr_states.items()],
        }
