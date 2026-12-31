"""Runs the LangGraph multi-agent workflow for a question and persists chat history / agent runs."""
from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone
from typing import Any

from app.agents.graph import AGENT_DESCRIPTIONS
from app.core.config import Settings
from app.core.errors import AppError
from app.core.logging import get_logger, log
from app.models.evidence import EvidenceItem
from app.services.db import Database

logger = get_logger("chat")

SUMMARY_KINDS: dict[str, dict[str, Any]] = {
    "daily": {"title": "Daily project summary", "days": 1,
              "question": "Give me a daily project summary of the last 24 hours across GitHub and Gmail: "
                          "development activity, email discussions, decisions, and items needing attention.",
              "overrides": {"sources": ["github", "gmail"], "intent": "summary", "correlate": True}},
    "weekly": {"title": "Weekly project summary", "days": 7,
               "question": "Give me a weekly project summary of the last 7 days across GitHub and Gmail: major "
                           "activities, decisions, unresolved issues and related email discussions.",
               "overrides": {"sources": ["github", "gmail"], "intent": "summary", "correlate": True}},
    "development": {"title": "Development activity summary", "days": 7,
                    "question": "Summarise recent development activity on GitHub: commits, pull requests, issues "
                                "and contributors.",
                    "overrides": {"sources": ["github"], "intent": "summary", "correlate": False}},
    "email": {"title": "Email discussion summary", "days": 7,
              "question": "Summarise the recent project email discussions in Gmail and list the important "
                          "decisions and follow-ups.",
              "overrides": {"sources": ["gmail"], "intent": "summary", "correlate": False}},
    "combined": {"title": "Combined GitHub and Gmail summary", "days": 7,
                 "question": "Give me a combined summary of GitHub and Gmail project activities, including how "
                             "email discussions relate to GitHub issues, pull requests and commits.",
                 "overrides": {"sources": ["github", "gmail"], "intent": "summary", "correlate": True}},
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ChatService:
    def __init__(self, settings: Settings, db: Database, graph: Any):
        self._s, self._db, self._graph = settings, db, graph

    async def ask(self, question: str, session_id: str | None = None, overrides: dict[str, Any] | None = None,
                  persist: bool = True) -> dict[str, Any]:
        session_id = session_id or uuid.uuid4().hex
        run_id = uuid.uuid4().hex
        history = [{"role": m["role"], "content": m["content"]}
                   for m in self._db.get_chat_messages(session_id, limit=6)] if persist else []
        started, started_at = time.perf_counter(), _now()
        state = {"run_id": run_id, "question": question, "history": history, "overrides": overrides or {},
                 "warnings": [], "trace": [], "workflow": {}}
        try:
            final = await self._graph.ainvoke(state, {"recursion_limit": 60})
        except Exception as exc:  # noqa: BLE001 - never crash the API on an agent failure
            log(logger, 40, "graph failed", run_id=run_id, error=type(exc).__name__)
            self._db.save_agent_run({"run_id": run_id, "question": question, "status": "failed", "started_at": started_at,
                                     "finished_at": _now(), "error": f"{type(exc).__name__}"})
            raise AppError("The agent workflow failed unexpectedly. Please try again.", code="agent_failed") from exc

        duration_ms = int((time.perf_counter() - started) * 1000)
        response = self._build_response(final, run_id, session_id, duration_ms)
        status = (final.get("workflow") or {}).get("status", "completed")
        self._db.save_agent_run({
            "run_id": run_id, "question": question, "status": status, "started_at": started_at,
            "finished_at": _now(), "duration_ms": duration_ms, "plan": final.get("plan"),
            "trace": final.get("trace"), "error": "; ".join((final.get("workflow") or {}).get("errors", [])) or None,
        })
        if persist:
            self._db.add_chat_message(session_id, "user", question)
            msg_id = self._db.add_chat_message(session_id, "assistant", response["answer"], {
                k: response[k] for k in ("sources", "findings", "warnings", "conflicts", "run_id", "degraded",
                                          "llm_error", "plan", "grounded")})
            response["message_id"] = msg_id
        return response

    @staticmethod
    def _build_response(final: dict[str, Any], run_id: str, session_id: str, duration_ms: int) -> dict[str, Any]:
        verification = final.get("verification") or {}
        answer_check = final.get("answer_check") or {}
        wf = final.get("workflow") or {}
        cited = set(final.get("citations", []))
        sources = [{**EvidenceItem(**e).model_dump(), "cited": e["ref"] in cited} for e in final.get("evidence", [])]
        sources.sort(key=lambda s: (not s["cited"], int(s["ref"][1:])))
        status = {r["id"]: r for r in verification.get("findings", [])}
        findings = [{**f, "status": status.get(f["id"], {}).get("status", "unchecked"),
                     "checks": status.get(f["id"], {}).get("checks", [])}
                    for f in final.get("analysis", {}).get("findings", [])]
        warnings = list(dict.fromkeys([*final.get("warnings", []), *verification.get("warnings", []),
                                       *answer_check.get("warnings", [])]))
        answer = final.get("answer") or ("The request could not be completed: "
                                         + ("; ".join(wf.get("errors", [])) or "no answer was produced."))
        return {
            "session_id": session_id, "run_id": run_id, "answer": answer, "sources": sources, "findings": findings,
            "warnings": warnings, "conflicts": verification.get("conflicts", []), "plan": final.get("plan"),
            "degraded": wf.get("status") in ("degraded", "failed"), "llm_error": final.get("llm_error"),
            "grounded": answer_check.get("grounded"), "duration_ms": duration_ms,
            "workflow": {"status": wf.get("status"), "attempts": wf.get("attempts"), "decisions": wf.get("decisions")},
            "trace": final.get("trace", []),
        }

    async def summarize(self, kind: str, days: int | None = None) -> dict[str, Any]:
        spec = SUMMARY_KINDS[kind]
        window = days or spec["days"]
        result = await self.ask(spec["question"], overrides={**spec["overrides"], "since_days": window}, persist=False)
        return {"kind": kind, "title": spec["title"], "days": window, **result}

    # ---------- history / evidence ----------
    def history(self, session_id: str | None) -> dict[str, Any]:
        sid = session_id or self._db.latest_session_id()
        return {"session_id": sid, "messages": self._db.get_chat_messages(sid) if sid else []}

    def clear_history(self) -> None:
        self._db.clear_chat()

    def evidence_log(self, limit: int = 30) -> list[dict[str, Any]]:
        """Evidence behind recent answers, newest first (for the Evidence & Sources page)."""
        out = []
        for m in self._db.recent_assistant_payloads(limit):
            out.append({"message_id": m["id"], "created_at": m["created_at"], "answer": m["content"][:300],
                        "sources": [s for s in m.get("sources", []) if s.get("cited")] or m.get("sources", [])[:5],
                        "findings": m.get("findings", []), "warnings": m.get("warnings", [])})
        return out

    # ---------- agents ----------
    def agent_status(self) -> dict[str, Any]:
        runs = self._db.list_agent_runs(30)
        last: dict[str, dict[str, Any]] = {}
        stats: dict[str, dict[str, int]] = {}
        for run in reversed(runs):  # oldest -> newest so `last` ends up newest
            for ev in run.get("trace") or []:
                a = ev["agent"]
                last[a] = {"status": ev["status"], "summary": ev.get("summary"), "at": run["started_at"],
                           "duration_ms": ev.get("duration_ms")}
                s = stats.setdefault(a, {"runs": 0, "errors": 0})
                s["runs"] += 1
                s["errors"] += ev["status"] != "ok"
        return {"llm": {"configured": self._s.llm_configured, "model": self._s.llm_model},
                "agents": [{"name": n, "description": d, "last": last.get(n), **stats.get(n, {"runs": 0, "errors": 0})}
                           for n, d in AGENT_DESCRIPTIONS.items()]}

    def agent_activity(self, limit: int = 20) -> list[dict[str, Any]]:
        return self._db.list_agent_runs(limit)
