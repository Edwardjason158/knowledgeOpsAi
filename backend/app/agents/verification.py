"""Agent 5 - Evidence Verification.

Phase 1 (before generation): checks every finding's quoted evidence against the source documents, flags unsupported or
conflicting claims and missing information, and marks each evidence item verified / not verified.
Phase 2 (after generation): checks the LLM answer - citation references must exist, and concrete specifics
(#issue numbers, commit SHAs, email addresses) must appear in the cited evidence.
"""
from __future__ import annotations

import asyncio
import re
from typing import Any

from app.agents.analysis import Lookup
from app.agents.planner import Plan
from app.agents.state import AgentDeps, AgentState, EvidenceBook
from app.models.document import parse_dt

CITE_RE = re.compile(r"\[(E\d+(?:\s*[,;]\s*E\d+)*)\]")
SPECIFIC_RE = re.compile(r"#\d+|\b[0-9a-f]{7,40}\b|[\w.+\-]+@[\w\-]+\.[\w.\-]+")
PROBLEM_RE = re.compile(r"\b(still (?:fail|broken|happen|crash|occur)\w*|not (?:yet )?fixed|re-?open\w*|regress\w*|"
                        r"doesn't work|does not work)\b", re.I)
NEUTRAL_RE = re.compile(r"could not be verified|no evidence|not available|not connected|no information|"
                        r"unable to|couldn't find|could not find|not enough", re.I)


def norm(text: str) -> str:
    return " ".join(text.lower().split())


def _contains(doc_text: str, quote: str) -> bool:
    q = norm(quote).rstrip("…").strip()
    return bool(q) and q in norm(doc_text)


# ------------------------------------------------------------------ phase 1
def verify_findings(state: AgentState, deps: AgentDeps) -> dict[str, Any]:
    plan = Plan(**state["plan"])
    book = EvidenceBook(state.get("evidence", []))
    lookup = Lookup(deps, state.get("live_docs", {}))
    findings = state.get("analysis", {}).get("findings", [])
    warnings: list[str] = []
    conflicts: list[dict[str, str]] = []

    for item in book.items:  # evidence-level check: the excerpt must really come from the stored document
        doc = lookup.get(item.doc_id)
        if doc is None:
            item.verified, item.verification_note = False, "Source document not found in the knowledge base"
        elif not _contains(doc.content, item.excerpt):
            item.verified, item.verification_note = False, "Excerpt does not match the stored document (re-sync advised)"
        else:
            item.verified = True
            item.verification_note = "Excerpt matches source document" + (" (live via MCP)" if item.origin == "live-mcp" else "")

    results: list[dict[str, Any]] = []
    for f in findings:
        checks = []
        for e in f["evidence"]:
            doc = lookup.get(e["doc_id"])
            ok = bool(doc and _contains(doc.content, e["quote"]))
            checks.append({"ref": e.get("ref"), "doc_id": e["doc_id"], "ok": ok,
                           "reason": "quote found in source" if ok else
                           ("source document missing" if doc is None else "quote not found in source")})
        passed = sum(c["ok"] for c in checks)
        status = "verified" if checks and passed == len(checks) else "partial" if passed else "unsupported"
        if f["kind"] == "unresolved_issue":  # state may have changed since the evidence was indexed
            doc = lookup.get(f["evidence"][0]["doc_id"])
            if doc and doc.state != "open":
                conflicts.append({"finding": f["id"], "detail": f"{doc.title} is now '{doc.state}', not open"})
                status = "partial"
        if f["kind"] == "relationship":
            gh, mail = lookup.get(f["relationship"]["github"]), lookup.get(f["relationship"]["email"])
            closed = parse_dt(gh.metadata.get("closed_at")) if gh else None
            last = parse_dt(mail.metadata.get("last_date")) if mail else None
            if gh and mail and closed and last and last > closed and PROBLEM_RE.search(mail.content):
                conflicts.append({"finding": f["id"], "detail":
                                  f"'{gh.title}' was closed on {closed:%Y-%m-%d}, but the later email thread "
                                  f"'{mail.title}' still describes a problem."})
            if f.get("level") == "possible":
                warnings.append(f"{f['id']}: relationship is only 'possible' (contextual match, no explicit identifier).")
        results.append({"id": f["id"], "status": status, "checks": checks})

    for src in plan.sources:
        if not any(i.source == src for i in book.items):
            warnings.append(f"No {'GitHub' if src == 'github' else 'Gmail'} evidence was retrieved, so claims about "
                            f"{'GitHub' if src == 'github' else 'Gmail'} cannot be verified.")
    if plan.needs_correlation and not any(f["kind"] == "relationship" for f in findings):
        warnings.append("No GitHub/Gmail relationship could be confirmed from identifiers, references or context.")
    for item in book.items:
        if item.verified is False:
            warnings.append(f"{item.ref} ({item.title}): {item.verification_note}.")

    by = lambda s: [r["id"] for r in results if r["status"] == s]  # noqa: E731
    return {
        "phase": "findings", "findings": results, "verified_ids": by("verified"), "partial_ids": by("partial"),
        "unsupported_ids": by("unsupported"), "conflicts": conflicts, "warnings": warnings,
        "evidence_verified": sum(1 for i in book.items if i.verified), "evidence_total": len(book.items),
        "_evidence": book.dump(),
    }


# ------------------------------------------------------------------ phase 2
def _statements(answer: str) -> list[str]:
    out: list[str] = []
    for line in answer.splitlines():
        line = line.strip().lstrip("-*•>0123456789. ").strip()
        if not line or line.startswith("#") or line.endswith(":") or line.startswith(("⚠", "Note", "---", "|")):
            continue
        out += [s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\[\"*])", line) if s.strip()]
    return out


def check_answer(answer: str, book: EvidenceBook) -> dict[str, Any]:
    valid = {i.ref for i in book.items}
    invalid: set[str] = set()

    def _clean(m: re.Match) -> str:
        refs = [r.strip() for r in re.split(r"[,;]", m.group(1))]
        keep = [r for r in refs if r in valid]
        invalid.update(r for r in refs if r not in valid)
        return f"[{', '.join(keep)}]" if keep else ""

    cleaned = CITE_RE.sub(_clean, answer)
    corpus = {i.ref: norm(f"{i.title} {i.excerpt} {i.metadata} {i.url or ''}") for i in book.items}
    all_text = " ".join(corpus.values())

    uncited, unsupported = [], []
    used: list[str] = []
    for st in _statements(cleaned):
        refs = [r.strip() for m in CITE_RE.findall(st) for r in re.split(r"[,;]", m)]
        used += [r for r in refs if r not in used]
        factual = bool(re.search(r"\d|#", st)) or len(st.split()) >= 8
        if factual and not refs and not NEUTRAL_RE.search(st):
            uncited.append(st[:200])
        specifics = [s for s in SPECIFIC_RE.findall(CITE_RE.sub("", st))
                     if s.startswith("#") or "@" in s or (re.search(r"\d", s) and re.search(r"[a-f]", s))]
        haystack = " ".join(corpus.get(r, "") for r in refs) if refs else all_text
        missing = [s for s in specifics if s.lower() not in haystack]
        if missing:
            unsupported.append({"statement": st[:200], "missing": missing})

    warnings = []
    if invalid:
        warnings.append(f"Removed citation(s) to non-existent evidence: {', '.join(sorted(invalid))}.")
    if unsupported:
        warnings.append(f"{len(unsupported)} statement(s) mention identifiers not found in the cited evidence.")
    if uncited:
        warnings.append(f"{len(uncited)} factual statement(s) have no citation and could not be verified.")
    return {"answer": cleaned, "citations": used, "invalid_refs": sorted(invalid), "uncited": uncited,
            "unsupported_specifics": unsupported, "warnings": warnings,
            "grounded": not unsupported and not invalid}


async def verification_step(state: AgentState, deps: AgentDeps) -> tuple[dict, str, dict]:
    if state.get("answer"):  # phase 2: verify the generated answer
        book = EvidenceBook(state.get("evidence", []))
        res = check_answer(state["answer"], book)
        update = {"answer": res["answer"], "citations": res["citations"], "answer_check": res}
        summary = (f"answer check: {len(res['citations'])} citation(s), {len(res['unsupported_specifics'])} unsupported "
                   f"specific(s), {len(res['uncited'])} uncited statement(s)")
        return update, summary, {"phase": "answer", "details": {k: res[k] for k in ("invalid_refs", "grounded", "warnings")}}
    res = await asyncio.to_thread(verify_findings, state, deps)
    evidence = res.pop("_evidence")
    summary = (f"findings: {len(res['verified_ids'])} verified, {len(res['partial_ids'])} partial, "
               f"{len(res['unsupported_ids'])} unsupported; {len(res['conflicts'])} conflict(s); "
               f"evidence verified {res['evidence_verified']}/{res['evidence_total']}")
    return ({"verification": res, "evidence": evidence}, summary,
            {"phase": "findings", "details": {k: res[k] for k in ("warnings", "conflicts")}})
