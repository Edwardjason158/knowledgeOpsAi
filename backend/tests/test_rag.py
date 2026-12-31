"""RAG: embeddings -> Qdrant -> semantic retrieval with metadata filters."""
from __future__ import annotations

import time

import pytest
from qdrant_client import QdrantClient

from app.core.errors import VectorStoreError
from app.integrations.github.normalizer import issue_doc
from app.integrations.gmail.normalizer import normalize_threads
from app.vector_store.qdrant_store import QdrantStore, SearchFilter
from tests.conftest import FakeEmbedder
from tests.data import REPO, gh_issues, gmail_threads


@pytest.fixture
def rag(container):
    docs = [issue_doc(REPO, i) for i in gh_issues()] + normalize_threads(gmail_threads())
    stats = container.ingestion.ingest(docs)
    return container, docs, stats


def test_ingest_stores_vectors_and_registry(rag):
    c, docs, stats = rag
    assert stats.documents == len(docs) == 6 and stats.chunks >= 6
    assert c.store.count() == stats.chunks
    assert c.store.count("github") > 0 and c.store.count("gmail") > 0
    assert c.db.count_documents() == 6


def test_semantic_search_returns_relevant_source_traceable_results(rag):
    c, *_ = rag
    hits = c.retriever.semantic("login crash null session expired token")
    assert hits[0].title.startswith("#12") or "login crash" in hits[0].title.lower()
    top = hits[0]
    assert top.source in ("github", "gmail") and top.doc_id and top.excerpt and top.url and top.timestamp


def test_metadata_filters_source_type_state_and_date(rag):
    c, *_ = rag
    only_mail = c.retriever.semantic("login catering roadmap", SearchFilter(source="gmail"))
    assert only_mail and all(h.source == "gmail" for h in only_mail)
    closed = c.retriever.semantic("database driver dark mode login", SearchFilter(source="github", states=["closed"]))
    assert [h.title for h in closed] == ["#5 Upgrade database driver"]
    recent = c.retriever.semantic("dark mode toggle", SearchFilter(source="github", since_ts=int(time.time()) - 5 * 86400))
    assert all("dark mode" not in h.title.lower() for h in recent)  # issue #7 was updated 30 days ago
    typed = c.retriever.semantic("login", SearchFilter(doc_types=["email_thread"]))
    assert typed and all(h.doc_type == "email_thread" for h in typed)


def test_identifier_lookup_is_exact(rag):
    c, *_ = rag
    hits = c.retriever.identifiers(["#12"])
    assert {h.doc_id for h in hits} >= {f"github:{REPO}:issue:12"}
    assert c.retriever.identifiers(["#99999"]) == []


def test_reingest_replaces_stale_chunks(rag):
    c, docs, stats = rag
    before = c.store.count()
    c.ingestion.ingest(docs)  # same documents again
    assert c.store.count() == before


def test_remove_source_deletes_vectors_and_registry(rag):
    c, *_ = rag
    removed = c.ingestion.remove_source("gmail")
    assert removed == 3 and c.store.count("gmail") == 0 and c.store.count("github") > 0
    assert c.db.count_documents(source="gmail") == 0
    assert c.retriever.semantic("catering party", SearchFilter(source="gmail")) == []


def test_reset_clears_everything(rag):
    c, *_ = rag
    c.ingestion.reset()
    assert c.store.count() == 0 and c.db.count_documents() == 0


def test_empty_collection_search_returns_empty(container):
    assert container.retriever.semantic("anything") == []


def test_dimension_mismatch_is_reported_clearly(tmp_path):
    client = QdrantClient(":memory:")
    QdrantStore(client, "c").ensure_collection(8)
    with pytest.raises(VectorStoreError, match="8-dim"):
        QdrantStore(client, "c").ensure_collection(16)


def test_qdrant_connection_failure_is_wrapped():
    store = QdrantStore(QdrantClient(url="http://127.0.0.1:1", timeout=1), "c")
    with pytest.raises(VectorStoreError):
        store.search(FakeEmbedder().embed_query("x"), 3)
    assert store.health()["ok"] is False


@pytest.mark.slow
def test_real_fastembed_model_ranks_semantically(tmp_path):
    """Uses the real embedding model + embedded Qdrant (downloads the model on first run)."""
    from app.core.config import Settings
    from app.embeddings.providers import build_embedder

    emb = build_embedder(Settings(data_dir=tmp_path, _env_file=None))
    assert emb.dimension == 384
    docs = ["The application crashes when the user session expires", "Catering menu for the office party"]
    vecs = emb.embed_documents(docs)
    q = emb.embed_query("authentication session bug")
    dot = lambda a, b: sum(x * y for x, y in zip(a, b))  # noqa: E731
    assert dot(q, vecs[0]) > dot(q, vecs[1])
