"""SQLite persistence: document registry, chat history, agent runs, sync state.

The registry holds the *normalised* documents (the same content that is chunked into Qdrant).
It powers exact-identifier lookups (#123, commit SHAs), structured analytics and the browse UIs.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from app.models.document import NormalizedDocument, parse_dt

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    doc_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    doc_type TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    timestamp TEXT,
    ts INTEGER NOT NULL DEFAULT 0,
    url TEXT,
    repo TEXT,
    state TEXT,
    metadata TEXT NOT NULL DEFAULT '{}',
    synced_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_documents_source_type ON documents(source, doc_type);
CREATE INDEX IF NOT EXISTS idx_documents_ts ON documents(ts);
CREATE TABLE IF NOT EXISTS chat_messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chat_session ON chat_messages(session_id, created_at);
CREATE TABLE IF NOT EXISTS agent_runs (
    run_id TEXT PRIMARY KEY,
    question TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    duration_ms INTEGER,
    plan TEXT,
    trace TEXT,
    error TEXT
);
CREATE TABLE IF NOT EXISTS sync_state (
    source TEXT PRIMARY KEY,
    last_success_at TEXT,
    last_attempt_at TEXT,
    last_error TEXT,
    stats TEXT NOT NULL DEFAULT '{}'
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        with self._lock:
            self._conn.executescript(SCHEMA)

    # ---------- helpers ----------
    def _exec(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.execute(sql, tuple(params))
            self._conn.commit()
            return cur

    def _query(self, sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, tuple(params)).fetchall()

    @staticmethod
    def _doc_from_row(row: sqlite3.Row) -> NormalizedDocument:
        return NormalizedDocument(
            doc_id=row["doc_id"],
            source=row["source"],
            doc_type=row["doc_type"],
            title=row["title"],
            content=row["content"],
            timestamp=parse_dt(row["timestamp"]),
            url=row["url"],
            metadata=json.loads(row["metadata"] or "{}"),
        )

    # ---------- documents ----------
    def upsert_documents(self, docs: Iterable[NormalizedDocument]) -> int:
        rows = [
            (
                d.doc_id, d.source, d.doc_type, d.title, d.content,
                d.timestamp.isoformat() if d.timestamp else None, d.ts, d.url,
                d.repo, d.state, json.dumps(d.metadata, default=str), _now(),
            )
            for d in docs
        ]
        with self._lock:
            self._conn.executemany(
                "INSERT OR REPLACE INTO documents (doc_id, source, doc_type, title, content, timestamp, ts, url,"
                " repo, state, metadata, synced_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                rows,
            )
            self._conn.commit()
        return len(rows)

    def get_document(self, doc_id: str) -> NormalizedDocument | None:
        rows = self._query("SELECT * FROM documents WHERE doc_id = ?", [doc_id])
        return self._doc_from_row(rows[0]) if rows else None

    def get_documents(self, doc_ids: list[str]) -> dict[str, NormalizedDocument]:
        if not doc_ids:
            return {}
        marks = ",".join("?" * len(doc_ids))
        rows = self._query(f"SELECT * FROM documents WHERE doc_id IN ({marks})", doc_ids)
        return {r["doc_id"]: self._doc_from_row(r) for r in rows}

    def list_documents(
        self,
        *,
        source: str | None = None,
        doc_types: list[str] | None = None,
        repo: str | None = None,
        state: str | list[str] | None = None,
        since_ts: int | None = None,
        until_ts: int | None = None,
        text: str | None = None,
        limit: int = 50,
        offset: int = 0,
        order: str = "recent",
    ) -> list[NormalizedDocument]:
        where, params = self._where(source, doc_types, repo, state, since_ts, until_ts, text)
        direction = "DESC" if order == "recent" else "ASC"
        sql = f"SELECT * FROM documents {where} ORDER BY ts {direction} LIMIT ? OFFSET ?"
        return [self._doc_from_row(r) for r in self._query(sql, [*params, limit, offset])]

    def count_documents(self, **filters: Any) -> int:
        where, params = self._where(
            filters.get("source"), filters.get("doc_types"), filters.get("repo"), filters.get("state"),
            filters.get("since_ts"), filters.get("until_ts"), filters.get("text"),
        )
        return self._query(f"SELECT COUNT(*) AS n FROM documents {where}", params)[0]["n"]

    @staticmethod
    def _where(source, doc_types, repo, state, since_ts, until_ts, text) -> tuple[str, list[Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if source:
            clauses.append("source = ?"); params.append(source)
        if doc_types:
            clauses.append(f"doc_type IN ({','.join('?' * len(doc_types))})"); params.extend(doc_types)
        if repo:
            clauses.append("repo = ?"); params.append(repo)
        if state:
            states = [state] if isinstance(state, str) else list(state)
            clauses.append(f"state IN ({','.join('?' * len(states))})"); params.extend(states)
        if since_ts:
            clauses.append("ts >= ?"); params.append(since_ts)
        if until_ts:
            clauses.append("ts <= ?"); params.append(until_ts)
        if text:
            clauses.append("(title LIKE ? OR content LIKE ?)"); params.extend([f"%{text}%", f"%{text}%"])
        return ("WHERE " + " AND ".join(clauses)) if clauses else "", params

    def find_documents_containing(
        self, needles: list[str], *, source: str | None = None, limit: int = 20
    ) -> list[NormalizedDocument]:
        """Exact-substring identifier lookup (issue numbers, SHAs, URLs)."""
        if not needles:
            return []
        clauses = " OR ".join(["content LIKE ? OR title LIKE ?"] * len(needles))
        params: list[Any] = []
        for n in needles:
            params.extend([f"%{n}%", f"%{n}%"])
        sql = f"SELECT * FROM documents WHERE ({clauses})"
        if source:
            sql += " AND source = ?"; params.append(source)
        sql += " ORDER BY ts DESC LIMIT ?"
        return [self._doc_from_row(r) for r in self._query(sql, [*params, limit])]

    def delete_documents_by_source(self, source: str) -> int:
        return self._exec("DELETE FROM documents WHERE source = ?", [source]).rowcount

    def delete_documents(self, doc_ids: list[str]) -> None:
        if doc_ids:
            self._exec(f"DELETE FROM documents WHERE doc_id IN ({','.join('?' * len(doc_ids))})", doc_ids)

    def distinct_repos(self) -> list[str]:
        rows = self._query("SELECT DISTINCT repo FROM documents WHERE repo IS NOT NULL ORDER BY repo")
        return [r["repo"] for r in rows]

    # ---------- chat ----------
    def add_chat_message(self, session_id: str, role: str, content: str, payload: dict[str, Any] | None = None) -> str:
        mid = uuid.uuid4().hex
        self._exec(
            "INSERT INTO chat_messages (id, session_id, role, content, payload, created_at) VALUES (?,?,?,?,?,?)",
            [mid, session_id, role, content, json.dumps(payload or {}, default=str), _now()],
        )
        return mid

    def get_chat_messages(self, session_id: str, limit: int = 200) -> list[dict[str, Any]]:
        rows = self._query(
            "SELECT * FROM (SELECT rowid AS rid, * FROM chat_messages WHERE session_id = ? ORDER BY rid DESC LIMIT ?)"
            " ORDER BY rid ASC",
            [session_id, limit],
        )
        return [self._chat_row(r) for r in rows]

    def latest_session_id(self) -> str | None:
        rows = self._query("SELECT session_id FROM chat_messages ORDER BY rowid DESC LIMIT 1")
        return rows[0]["session_id"] if rows else None

    def recent_assistant_payloads(self, limit: int = 30) -> list[dict[str, Any]]:
        rows = self._query(
            "SELECT * FROM chat_messages WHERE role = 'assistant' ORDER BY rowid DESC LIMIT ?", [limit]
        )
        return [self._chat_row(r) for r in rows]

    @staticmethod
    def _chat_row(r: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": r["id"], "session_id": r["session_id"], "role": r["role"], "content": r["content"],
            "created_at": r["created_at"], **json.loads(r["payload"] or "{}"),
        }

    def clear_chat(self) -> None:
        self._exec("DELETE FROM chat_messages")

    # ---------- agent runs ----------
    def save_agent_run(self, run: dict[str, Any]) -> None:
        self._exec(
            "INSERT OR REPLACE INTO agent_runs (run_id, question, status, started_at, finished_at, duration_ms,"
            " plan, trace, error) VALUES (?,?,?,?,?,?,?,?,?)",
            [
                run["run_id"], run["question"], run["status"], run["started_at"], run.get("finished_at"),
                run.get("duration_ms"), json.dumps(run.get("plan"), default=str),
                json.dumps(run.get("trace"), default=str), run.get("error"),
            ],
        )

    def list_agent_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self._query("SELECT * FROM agent_runs ORDER BY started_at DESC LIMIT ?", [limit])
        return [
            {
                "run_id": r["run_id"], "question": r["question"], "status": r["status"],
                "started_at": r["started_at"], "finished_at": r["finished_at"], "duration_ms": r["duration_ms"],
                "plan": json.loads(r["plan"] or "null"), "trace": json.loads(r["trace"] or "[]"), "error": r["error"],
            }
            for r in rows
        ]

    # ---------- sync state ----------
    def get_sync_state(self, source: str) -> dict[str, Any]:
        rows = self._query("SELECT * FROM sync_state WHERE source = ?", [source])
        if not rows:
            return {"source": source, "last_success_at": None, "last_attempt_at": None, "last_error": None, "stats": {}}
        r = rows[0]
        return {
            "source": source, "last_success_at": r["last_success_at"], "last_attempt_at": r["last_attempt_at"],
            "last_error": r["last_error"], "stats": json.loads(r["stats"] or "{}"),
        }

    def record_sync(self, source: str, *, ok: bool, error: str | None, stats: dict[str, Any] | None = None) -> None:
        prev = self.get_sync_state(source)
        now = _now()
        self._exec(
            "INSERT OR REPLACE INTO sync_state (source, last_success_at, last_attempt_at, last_error, stats)"
            " VALUES (?,?,?,?,?)",
            [
                source, now if ok else prev["last_success_at"], now, error,
                json.dumps(stats if stats is not None else prev["stats"]),
            ],
        )

    def clear_sync_state(self, source: str) -> None:
        self._exec("DELETE FROM sync_state WHERE source = ?", [source])
