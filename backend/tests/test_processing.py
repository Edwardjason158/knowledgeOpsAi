"""Chunking, email parsing and normalisation."""
from __future__ import annotations

import base64

from app.integrations.github.normalizer import commit_doc, issue_doc, normalize_repository_bundle, pull_request_doc
from app.integrations.gmail.normalizer import MESSAGE_SEP, normalize_threads
from app.integrations.gmail.parsing import extract_body, strip_quoted_reply
from app.models.document import NormalizedDocument
from app.rag.chunker import chunk_document, split_text
from tests.data import REPO, gh_comments, gh_commits, gh_issues, gh_prs, gh_repo, gmail_threads


def test_split_text_respects_size_and_overlaps():
    text = "\n\n".join(f"Paragraph {i}. " + "word " * 40 for i in range(12))
    chunks = split_text(text, size=500, overlap=100)
    assert len(chunks) > 3
    assert all(len(c) <= 700 for c in chunks)
    # overlap: the start of chunk n+1 reappears at the end of chunk n
    first_words = chunks[1].split()[:3]
    assert " ".join(first_words) in chunks[0]


def test_split_text_handles_long_unbroken_text_and_empty():
    assert split_text("") == []
    assert all(len(c) <= 300 for c in split_text("x" * 2000, size=300, overlap=0))


def test_email_threads_split_on_message_boundaries():
    doc = normalize_threads(gmail_threads())[0]
    chunks = chunk_document(doc, size=250, overlap=0)
    assert len(chunks) >= 2
    assert all(c.doc_id == doc.doc_id and c.source == "gmail" for c in chunks)
    assert chunks[0].index == 0 and chunks[-1].index == len(chunks) - 1 == chunks[0].total - 1
    assert chunks[0].metadata["thread_id"] == "thr0000000001"
    assert chunks[0].url == doc.url


def test_chunk_ids_are_stable():
    doc = normalize_threads(gmail_threads())[0]
    assert [c.chunk_id for c in chunk_document(doc)] == [c.chunk_id for c in chunk_document(doc)]


def test_strip_quoted_reply_removes_history():
    text = "Sounds good.\n\nOn Mon, Jan 5, Pat <pat@acme.com> wrote:\n> old text\n> more"
    assert strip_quoted_reply(text) == "Sounds good."
    assert strip_quoted_reply("Hi\n> quoted\nBye") == "Hi\nBye"


def test_extract_body_prefers_plain_and_falls_back_to_html():
    enc = lambda s: base64.urlsafe_b64encode(s.encode()).decode()  # noqa: E731
    plain = {"mimeType": "multipart/alternative", "parts": [
        {"mimeType": "text/plain", "body": {"data": enc("Plain body")}},
        {"mimeType": "text/html", "body": {"data": enc("<p>HTML body</p>")}}]}
    assert extract_body(plain) == "Plain body"
    html_only = {"mimeType": "text/html", "body": {"data": enc("<div>Hello<br>World</div><style>x{}</style>")}}
    assert extract_body(html_only).split() == ["Hello", "World"]


def test_github_normalisation_produces_consistent_documents():
    bundle = {"repo": gh_repo(), "branches": [{"name": "main"}], "contributors": [{"login": "dana", "contributions": 4}],
              "docs": [{"path": "README.md", "url": "u", "content": "hello readme"}], "commits": gh_commits(),
              "issues": gh_issues(), "pull_requests": gh_prs(), "comments": {12: gh_comments()}}
    docs = normalize_repository_bundle(bundle)
    kinds = sorted({d.doc_type for d in docs})
    assert kinds == ["commit", "documentation", "issue", "pull_request", "repository"]
    for d in docs:
        assert isinstance(d, NormalizedDocument)
        assert d.doc_id.startswith(f"github:{REPO}:") and d.title and d.content and d.metadata["repo"] == REPO
    issue = next(d for d in docs if d.doc_id.endswith("issue:12"))
    assert issue.state == "open" and "Reproduced on staging" in issue.content and issue.url.endswith("/issues/12")
    assert next(d for d in docs if d.doc_type == "repository").metadata["branches"] == ["main"]


def test_pr_state_reports_merged():
    pr = {**gh_prs()[0], "state": "closed", "merged_at": "2026-01-01T00:00:00Z"}
    assert pull_request_doc(REPO, pr).state == "merged"
    assert commit_doc(REPO, gh_commits()[0]).title.startswith("Fix null session crash")
    assert issue_doc(REPO, gh_issues()[1]).metadata["labels"] == []


def test_gmail_normalisation_keeps_participants_and_traceable_url():
    docs = normalize_threads(gmail_threads() + [{"id": "empty", "subject": "x", "messages": []}])
    assert len(docs) == 3  # the empty thread is dropped
    d = docs[0]
    assert d.doc_id == "gmail:thread:thr0000000001" and d.title == "Hotfix plan for login crash"
    assert d.metadata["senders"] == ["dana@acme.com", "pat@acme.com"] and d.metadata["message_count"] == 2
    assert d.url.endswith("#all/thr0000000001") and MESSAGE_SEP in d.content and d.timestamp is not None
