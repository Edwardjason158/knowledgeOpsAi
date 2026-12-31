"""LangGraph assembly: planner -> workflow hub <-> {retrieval, analysis, verification, generation}."""
from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from app.agents.analysis import analysis_step
from app.agents.generation import generation_step
from app.agents.planner import planner_step
from app.agents.retrieval import retrieval_step
from app.agents.state import AgentDeps, AgentState, instrumented
from app.agents.verification import verification_step
from app.agents.workflow import route_after_workflow, workflow_node

AGENT_DESCRIPTIONS = {
    "planner": "Understands the question, selects sources/filters/identifiers and breaks it into sub-tasks.",
    "retrieval": "Semantic search in Qdrant with metadata filters, identifier lookup, live MCP fallback.",
    "analysis": "Finds unresolved work, email decisions, activity and GitHub<->Gmail relationships.",
    "workflow": "Coordinates steps, tracks attempts, retries failures and degrades gracefully.",
    "verification": "Verifies findings and the generated answer against source evidence.",
    "generation": "LLM answer generation (OpenRouter) strictly from verified evidence.",
}


def build_graph(deps: AgentDeps):
    g = StateGraph(AgentState)
    workers = {
        "planner": planner_step, "retrieval": retrieval_step, "analysis": analysis_step,
        "verification": verification_step, "generation": generation_step,
    }
    for name, fn in workers.items():
        g.add_node(name, instrumented(name, deps, fn))
        g.add_edge(name, "workflow")
    g.add_node("workflow", workflow_node(deps))
    g.add_edge(START, "planner")
    g.add_conditional_edges("workflow", route_after_workflow, {**{n: n for n in workers}, END: END})
    return g.compile()
