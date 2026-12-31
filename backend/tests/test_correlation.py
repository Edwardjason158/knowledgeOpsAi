"""Cross-source correlation: relationships need identifiers / references / context, never word similarity alone."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.agents.correlation import find_relationships
from app.integrations.github.normalizer import commit_doc, issue_doc
from app.integrations.gmail.normalizer import normalize_threads
from app.models.document import NormalizedDocument
from tests.data import REPO, ago, gh_commits, gh_issues, gmail_threads, message


def _docs():
    gh = [issue_doc(REPO, i) for i in gh_issues()] + [commit_doc(REPO, c) for c in gh_commits()]
    return gh, normalize_threads(gmail_threads())


def test_explicit_url_and_commit_sha_relationships_are_found():
    gh, mail = _docs()
    rels = find_relationships(gh, mail)
    by_pair = {(r.github_doc_id, r.email_doc_id): r for r in rels}
    issue_rel = by_pair[(f"github:{REPO}:issue:12", "gmail:thread:thr0000000001")]
    assert issue_rel.level == "explicit" and f"{REPO}/issues/12" in issue_rel.email_quote
    commit_rel = by_pair[(f"github:{REPO}:commit:{gh_commits()[0]['sha']}", "gmail:thread:thr0000000001")]
    assert commit_rel.level == "explicit" and "abc1234" in commit_rel.email_quote


def test_unrelated_threads_are_not_linked():
    gh, mail = _docs()
    related_threads = {r.email_doc_id for r in find_relationships(gh, mail)}
    assert "gmail:thread:thr0000000002" not in related_threads  # office party


def test_word_similarity_alone_never_creates_a_relationship():
    gh = [NormalizedDocument(doc_id="g1", source="github", doc_type="issue", title="#3 Checkout fails", content=
          "Checkout fails with timeout while processing payments gateway", url="u",
          timestamp=datetime.now(timezone.utc) - timedelta(days=40), metadata={"number": 3, "repo": "o/r", "state": "open"})]
    mail = normalize_threads([{"id": "t1" * 6, "subject": "Payments gateway timeout", "messages": [
        message("m", "t1" * 6, "Payments gateway timeout", "a@x.com", "b@x.com", 0,
                "Checkout fails with timeout while processing payments gateway")]}])
    assert find_relationships(gh, mail) == []  # same words, 40 days apart, no identifier


def test_bare_issue_number_is_probable_with_date_support_and_possible_without():
    def mail_doc(days):
        return normalize_threads([{"id": "tt" * 6, "subject": "Status", "messages": [
            message("m", "tt" * 6, "Status", "a@x.com", "b@x.com", days, "Any news on #12 ?")]}])
    gh = [issue_doc(REPO, gh_issues()[0])]
    assert find_relationships(gh, mail_doc(1))[0].level == "probable"
    assert find_relationships(gh, mail_doc(120))[0].level == "possible"


def test_contextual_match_needs_participant_or_many_rare_shared_terms_and_proximity():
    commit = {**gh_commits()[1], "message": "Refactor invoice reconciliation scheduler", "date": ago(1)}
    gh = [commit_doc(REPO, commit)]
    fillers = [NormalizedDocument(doc_id=f"f{i}", source="github", doc_type="commit", title=f"c{i}",
                                  content=f"unrelated change number {i}", metadata={"repo": REPO}) for i in range(12)]
    near = normalize_threads([{"id": "cc" * 6, "subject": "Invoice reconciliation scheduler delays", "messages": [
        message("m", "cc" * 6, "Invoice reconciliation scheduler delays", "sam@acme.com", "b@x.com", 1,
                "The invoice reconciliation scheduler is delayed again")]}])
    rels = find_relationships(gh + fillers, near)
    assert rels and rels[0].level == "probable" and "Shared participant sam@acme.com" in rels[0].reasons[0]
    # same words, different people, 30 days apart -> no relationship
    far = normalize_threads([{"id": "dd" * 6, "subject": "Invoice reconciliation scheduler delays", "messages": [
        message("m", "dd" * 6, "x", "z@z.com", "b@x.com", 30, "invoice reconciliation scheduler")]}])
    assert find_relationships(gh + fillers, far) == []
