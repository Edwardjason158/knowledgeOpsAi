"""Agent 4 - Workflow agent: coordinates execution, tracks step status and attempts, and decides routing
(retry, relax filters, degrade gracefully, finish). All routing in the LangGraph goes through this node."""
from __future__ import annotations

import copy
import time
from typing import Any

from langgraph.graph import END

from app.agents.planner import Plan
from app.agents.state import AgentDeps, AgentState
from app.core.logging import get_logger, log

logger = get_logger("agents.workflow")


def _successor(name: str, state: AgentState) -> str:
    has_answer = bool(state.get("answer"))
    if name == "planner":
        return "retrieval"
    if name == "retrieval":
        return "analysis" if state.get("evidence") else "generation"  # nothing retrieved -> skip analysis
    if name == "analysis":
        return "verification"
    if name == "verification":
        return END if has_answer else "generation"
    if name == "generation":
        return "verification" if has_answer else END
    return END


def workflow_node(deps: AgentDeps):
    max_attempts = deps.settings.agent_max_retries + 1

    async def node(state: AgentState) -> dict[str, Any]:
        wf = copy.deepcopy(state.get("workflow") or {})
        wf.setdefault("attempts", {}); wf.setdefault("relax", False); wf.setdefault("degraded", False)
        wf.setdefault("errors", []); wf.setdefault("decisions", []); wf.setdefault("status", "running")
        step = state["step"]
        name = step["name"]
        key = f"{name}:{step['phase']}" if step.get("phase") else name
        wf["attempts"][name] = wf["attempts"].get(name, 0) + 1
        attempt = wf["attempts"][name]

        if not step["ok"]:
            if name == "planner":
                nxt, decision = END, f"planner failed ({step['error']}); aborting"
                wf["status"] = "failed"
            elif step["retryable"] and attempt < max_attempts:
                nxt, decision = name, f"{key} failed ({step['error']}); retry {attempt}/{max_attempts - 1}"
            else:
                wf["degraded"] = True
                wf["errors"].append(f"{key}: {step['error']}")
                nxt = _successor(name, state)
                decision = f"{key} failed ({step['error']}); continuing in degraded mode"
                if name == "generation":
                    nxt, wf["status"] = END, "failed"
        else:
            plan = Plan(**state["plan"]) if state.get("plan") else None
            if (name == "retrieval" and step.get("empty") and not wf["relax"] and plan
                    and (plan.since_days or plan.states) and attempt < max_attempts):
                wf["relax"] = True
                nxt, decision = "retrieval", "no evidence with time/state filters; retrying with relaxed filters"
            else:
                nxt = _successor(name, state)
                decision = f"{key} ok -> {nxt if nxt != END else 'finish'}"
                if name == "retrieval" and step.get("empty"):
                    decision += " (no evidence: analysis skipped)"

        if nxt == END and wf["status"] == "running":
            wf["status"] = "degraded" if (wf["degraded"] or state.get("llm_error")) else "completed"
        wf["decisions"].append(decision)
        wf["next"] = nxt
        log(logger, 20, "workflow decision", decision=decision, next=str(nxt))
        event = {"agent": "workflow", "status": "ok", "started_at": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()),
                 "duration_ms": 0, "summary": decision, "error": None,
                 "details": {"attempts": dict(wf["attempts"]), "relax": wf["relax"], "status": wf["status"]}}
        return {"workflow": wf, "trace": [event]}

    return node


def route_after_workflow(state: AgentState) -> str:
    return state["workflow"]["next"]
