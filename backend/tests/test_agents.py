"""LangGraph multi-agent workflow: planner, retrieval, analysis, workflow, verification, generation."""
from __future__ import annotations

import pytest

from app.agents.planner import heuristic_plan
from app.agents.state import AgentDeps, EvidenceBook
from app.agents.verification import check_answer, verify_findings
from app.core.errors import IntegrationAuthError, UpstreamError
from app.models.evidence import EvidenceItem
from tests.conftest import FakeGateway, FakeLLM
from tests.data import REPO, gmail_threads, message


def agents_seen(result):
    return [e["agent"] for e in result["trace"]]


def deps_of(c) -> AgentDeps:
    return AgentDeps(settings=c.settings, db=c.db, retriever=c.retriever, gateway=c.gateway,
                     llm_factory=lambda: FakeLLM())


# ---------------------------------------------------------------- planner
@pytest.mark.parametrize("question,sources,intent", [
    ("Summarise recent GitHub commits", ["github"], "commits"),
    ("What are the unresolved issues?", ["github"], "issues"),
    ("Summarise the latest project discussions from Gmail", ["gmail"], "emails"),
    ("What important decisions were made in recent emails?", ["gmail"], "emails"),
    ("Are there any emails related to the open GitHub issues?", ["github", "gmail"], "cross_source"),
    ("Give me a combined summary of GitHub and Gmail project activities", ["github", "gmail"], "summary"),
    ("What is the current status of my project?", ["github", "gmail"], "overview"),
    ("Which tasks appear to require attention?", ["github", "gmail"], "overview"),
])
def test_planner_routes_questions_to_sources(question, sources, intent):
    plan = heuristic_plan(question)
    assert plan.sources == sources and plan.intent == intent
    assert plan.tasks and all(t.query for t in plan.tasks)


def test_planner_extracts_window_state_identifiers_and_repo():
    p = heuristic_plan("What are the important project updates from the last seven days?")
    assert p.since_days == 7
    assert heuristic_plan("anything in the last 2 weeks").since_days == 14
    p = heuristic_plan("Is #12 still open? See abc1234 in acme/webapp", known_repos=["acme/webapp"])
    assert p.identifiers == ["#12", "abc1234"] and p.repo == "acme/webapp" and p.states == ["open"]
    assert heuristic_plan("show me closed issues").states == ["closed", "merged"]
    assert heuristic_plan("emails vs issues", None).needs_correlation


def test_planner_decomposes_cross_source_into_tasks():
    plan = heuristic_plan("Are there emails related to the open GitHub issues?")
    assert [t.sources for t in plan.tasks] == [["github"], ["gmail"], []]  # github, gmail, correlation


# ---------------------------------------------------------------- end-to-end graph
async def test_cross_source_question_correlates_and_verifies_evidence(synced):
    res = await synced.chat.ask("Are there any emails related to the open GitHub issues?")
    assert agents_seen(res) == ["planner", "workflow", "retrieval", "workflow", "analysis", "workflow",
                                "verification", "workflow", "generation", "workflow", "verification", "workflow"]
    rel = [f for f in res["findings"] if f["kind"] == "relationship"]
    assert rel and rel[0]["level"] == "explicit" and rel[0]["status"] == "verified"
    assert "thr0000000001" in rel[0]["relationship"]["email"] and rel[0]["relationship"]["github"].endswith("issue:12")
    src = {s["doc_id"]: s for s in res["sources"]}
    assert f"github:{REPO}:issue:12" in src and "gmail:thread:thr0000000001" in src
    assert all(s["verified"] for s in res["sources"]) and src["gmail:thread:thr0000000001"]["url"].startswith("https://mail.google.com")
    assert res["answer"].strip() and res["grounded"] is True and not res["degraded"]
    assert res["workflow"]["status"] == "completed"
    assert "no related" not in " ".join(res["warnings"]).lower()


async def test_prompt_contains_only_retrieved_context(synced, llm):
    await synced.chat.ask("What are the unresolved issues?")
    assert "EVIDENCE:" in llm.last_prompt and "#12 Login crashes on null session" in llm.last_prompt
    assert "Office party" not in llm.last_prompt  # unrelated email never enters a GitHub-only prompt


async def test_unresolved_issues_flag_attention_items(synced):
    res = await synced.chat.ask("Which tasks appear to require attention?")
    unresolved = [f for f in res["findings"] if f["kind"] == "unresolved_issue"]
    texts = " ".join(f["claim"] for f in unresolved)
    assert "#12" in texts and "discussed in 1 email thread" in texts
    stale = next(f for f in unresolved if "#7" in f["claim"])
    assert "no activity for 30 days" in stale["claim"] and stale["status"] == "verified"
    assert all(f["status"] == "verified" for f in unresolved)


async def test_decisions_come_with_quoted_evidence(synced):
    res = await synced.chat.ask("What important decisions were made in recent emails?")
    decisions = [f for f in res["findings"] if f["kind"] == "decision"]
    assert any("ship the hotfix on Friday" in f["claim"] for f in decisions)
    assert all(f["status"] == "verified" and f["evidence"][0]["quote"] in f["claim"] for f in decisions)


async def test_fabricated_citations_and_identifiers_are_caught(make_container, gateway):
    c = make_container(gateway=gateway, llm=FakeLLM(fabricate=True), openrouter_api_key="k")
    await c.sync.sync(["github", "gmail"])
    res = await c.chat.ask("What are the unresolved issues?")
    assert "[E77]" not in res["answer"]
    joined = " ".join(res["warnings"])
    assert "non-existent evidence: E77" in joined and "not found in the cited evidence" in joined
    assert res["grounded"] is False


async def test_llm_transient_failures_are_retried_by_workflow_agent(make_container, gateway):
    llm = FakeLLM(fail=2)
    c = make_container(gateway=gateway, llm=llm, openrouter_api_key="k")
    await c.sync.sync(["github"])
    res = await c.chat.ask("Summarise recent GitHub commits")
    assert llm.calls == 3 and res["workflow"]["attempts"]["generation"] == 3 and not res["llm_error"]
    assert any("retry" in d for d in res["workflow"]["decisions"])


async def test_llm_outage_degrades_to_verified_extractive_answer(make_container, gateway):
    llm = FakeLLM(fail=99)
    c = make_container(gateway=gateway, llm=llm, openrouter_api_key="k")
    await c.sync.sync(["github", "gmail"])
    res = await c.chat.ask("Which tasks appear to require attention?")
    assert llm.calls == 3 and res["degraded"] and res["llm_error"]
    assert "language model is unavailable" in res["answer"] and "#12" in res["answer"]
    assert res["sources"] and res["workflow"]["status"] == "degraded"


async def test_llm_not_configured_is_explained(make_container, gateway):
    c = make_container(gateway=gateway)  # no llm double and no OPENROUTER_API_KEY
    await c.sync.sync(["github"])
    res = await c.chat.ask("Summarise recent GitHub commits")
    assert "OPENROUTER_API_KEY" in res["llm_error"] and res["sources"] and res["degraded"]


async def test_no_evidence_means_no_llm_call_and_clear_message(make_container, llm):
    c = make_container(gateway=FakeGateway(connected=set()), llm=llm, openrouter_api_key="k")
    res = await c.chat.ask("Summarise recent GitHub commits")
    assert llm.calls == 0 and "could not find" in res["answer"].lower()
    assert any("not connected" in w for w in res["warnings"]) and res["sources"] == []
    assert agents_seen(res) == ["planner", "workflow", "retrieval", "workflow", "generation", "workflow",
                                "verification", "workflow"]  # analysis skipped by the workflow agent


async def test_empty_time_window_retries_with_relaxed_filters(make_container, gateway):
    old = [{**t, "messages": [message("m1", t["id"], t["subject"], "a@x.com", "b@x.com", 20, "Budget review notes")]}
           for t in gmail_threads()[:1]]
    gateway.data[("gmail", "fetch_threads")] = old
    c = make_container(gateway=gateway, llm=FakeLLM(), openrouter_api_key="k")
    await c.sync.sync(["gmail"])
    res = await c.chat.ask("Summarise emails from the last 3 days")
    assert res["workflow"]["attempts"]["retrieval"] == 2
    assert any("relaxed filters" in d for d in res["workflow"]["decisions"])
    assert any("closest matches" in w for w in res["warnings"]) and res["sources"]


async def test_unsynced_source_is_read_live_through_mcp_with_retry(make_container, gateway, llm):
    gateway.errors[("github", "list_repositories")] = [UpstreamError("network blip")]
    c = make_container(gateway=gateway, llm=llm, openrouter_api_key="k")
    res = await c.chat.ask("What are the unresolved issues?")
    assert res["workflow"]["attempts"]["retrieval"] == 2
    assert {s["origin"] for s in res["sources"]} == {"live-mcp"} and all(s["verified"] for s in res["sources"])
    assert any("has not been synced" in w for w in res["warnings"])
    assert ("github", "list_repositories", {"limit": 3}) in gateway.calls


async def test_live_auth_failure_is_reported_not_retried(make_container, gateway, llm):
    gateway.errors[("github", "list_repositories")] = IntegrationAuthError("GitHub rejected the access token")
    c = make_container(gateway=gateway, llm=llm, openrouter_api_key="k")
    res = await c.chat.ask("Summarise recent GitHub commits")
    assert res["workflow"]["attempts"]["retrieval"] == 1 and llm.calls == 0
    assert "rejected the access token" in res["answer"]


async def test_chat_history_gives_follow_up_context(synced, llm):
    first = await synced.chat.ask("Summarise recent GitHub commits")
    await synced.chat.ask("And the open issues?", session_id=first["session_id"])
    hist = synced.chat.history(first["session_id"])["messages"]
    assert [m["role"] for m in hist] == ["user", "assistant", "user", "assistant"]
    assert hist[1]["sources"] and hist[1]["run_id"] == first["run_id"]


# ---------------------------------------------------------------- verification agent (units)
def _book(*items) -> EvidenceBook:
    b = EvidenceBook()
    for i in items:
        b.add(EvidenceItem(doc_id=i, source="github", doc_type="issue", title=f"#12 Title {i}",
                           excerpt="Login crashes on null session", metadata={"number": 12}))
    return b


def test_check_answer_strips_invalid_refs_and_flags_unsupported_specifics():
    book = _book("a")
    res = check_answer("Issue #12 is open [E1]. It was fixed in #77 [E1]. Also see [E9].", book)
    assert "[E9]" not in res["answer"] and res["invalid_refs"] == ["E9"]
    assert res["unsupported_specifics"][0]["missing"] == ["#77"] and res["grounded"] is False
    assert res["citations"] == ["E1"]


def test_check_answer_flags_uncited_factual_statements_but_not_neutral_ones():
    res = check_answer("The team shipped 3 releases last month.\n\nI could not verify the deployment date.", _book("a"))
    assert len(res["uncited"]) == 1 and "3 releases" in res["uncited"][0]


async def test_verification_detects_changed_state_and_missing_documents(synced):
    res = await synced.chat.ask("Which tasks appear to require attention?")
    state = {"plan": res["plan"], "evidence": [s for s in res["sources"]],
             "analysis": {"findings": [f for f in res["findings"]]}, "live_docs": {}}
    # the issue is closed in the registry after the analysis ran -> conflict; one document disappears -> unsupported
    doc = synced.db.get_document(f"github:{REPO}:issue:12")
    synced.db.upsert_documents([doc.model_copy(update={"metadata": {**doc.metadata, "state": "closed"}})])
    synced.db.delete_documents(["github:acme/webapp:issue:7"])
    out = verify_findings(state, deps_of(synced))
    assert any("#12" in c["detail"] for c in out["conflicts"])
    assert out["unsupported_ids"]  # findings about the removed #7
    assert any("Source document not found" in w for w in out["warnings"])


async def test_verification_flags_closed_issue_with_later_problem_email(make_container, gateway, llm):
    from tests.data import ago, gh_issues
    closed = {**gh_issues()[0], "state": "closed", "closed_at": ago(3), "updated_at": ago(3)}
    gateway.data[("github", "list_issues")] = lambda **kw: [closed]
    threads = gmail_threads()
    threads[0]["messages"][1]["body"] = "Commit abc1234 shipped, but the crash is still happening for some customers."
    gateway.data[("gmail", "fetch_threads")] = threads
    c = make_container(gateway=gateway, llm=llm, openrouter_api_key="k")
    await c.sync.sync(["github", "gmail"])
    res = await c.chat.ask("Are there emails related to the GitHub issues?")
    assert any("was closed on" in x["detail"] and "still describes a problem" in x["detail"] for x in res["conflicts"])
    assert any(f["kind"] == "relationship" for f in res["findings"])

# ---------------------------------------------------------------- workflow agent (units)
async def test_workflow_agent_routing_decisions(container):
    from langgraph.graph import END
    from app.agents.workflow import workflow_node
    node = workflow_node(deps_of(container))
    plan = heuristic_plan("What are the unresolved issues?").model_dump()

    async def decide(step, state=None, wf=None):
        base = {"plan": plan, "step": step, "workflow": wf or {}, **(state or {})}
        return (await node(base))["workflow"]

    ok = lambda name, **kw: {"name": name, "ok": True, "error": None, "retryable": False, **kw}  # noqa: E731
    assert (await decide(ok("planner")))["next"] == "retrieval"
    assert (await decide(ok("retrieval"), {"evidence": [{"x": 1}]}))["next"] == "analysis"
    wf = await decide(ok("retrieval", empty=True), {"evidence": []})
    assert wf["next"] == "retrieval" and wf["relax"] is True
    wf = await decide(ok("retrieval", empty=True), {"evidence": []}, wf)
    assert wf["next"] == "generation"  # already relaxed -> give up retrieving
    fail = {"name": "analysis", "ok": False, "error": "boom", "retryable": False}
    wf = await decide(fail, {"evidence": [{"x": 1}]})
    assert wf["next"] == "verification" and wf["degraded"] and wf["errors"] == ["analysis: boom"]
    transient = {"name": "retrieval", "ok": False, "error": "net", "retryable": True}
    wf = await decide(transient)
    assert wf["next"] == "retrieval"
    for _ in range(2):
        wf = await decide(transient, None, wf)
    assert wf["next"] == "generation" and wf["degraded"]  # retries exhausted -> degrade, don't loop forever
    wf = await decide(ok("verification", phase="answer"), {"answer": "x"})
    assert wf["next"] == END and wf["status"] == "completed"
    wf = await decide({"name": "planner", "ok": False, "error": "x", "retryable": False})
    assert wf["next"] == END and wf["status"] == "failed"
