"""Retrieval: semantic search in Qdrant, exact identifier lookup and recency listing from the registry."""
from __future__ import annotations

from app.core.config import Settings
from app.embeddings.providers import Embedder
from app.models.document import NormalizedDocument
from app.models.evidence import EvidenceItem, Origin
from app.services.db import Database
from app.vector_store.qdrant_store import QdrantStore, SearchFilter

EXCERPT_CHARS = 700
META_KEYS = ("repo", "state", "number", "author", "labels", "sha", "thread_id", "message_count", "senders",
             "recipients", "created_at", "updated_at", "closed_at", "merged_at", "last_from", "author_email")


def excerpt_of(text: str, limit: int = EXCERPT_CHARS) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def evidence_from_doc(doc: NormalizedDocument, *, origin: Origin, score: float = 0.0, text: str | None = None) -> EvidenceItem:
    return EvidenceItem(
        doc_id=doc.doc_id, source=doc.source, doc_type=doc.doc_type, title=doc.title,
        excerpt=excerpt_of(text if text is not None else doc.content),
        timestamp=doc.timestamp.isoformat() if doc.timestamp else None, url=doc.url, score=round(score, 4),
        origin=origin, metadata={k: doc.metadata[k] for k in META_KEYS if k in doc.metadata},
    )


class Retriever:
    def __init__(self, settings: Settings, db: Database, store: QdrantStore, embedder: Embedder):
        self._s, self._db, self._store, self._embedder = settings, db, store, embedder

    def semantic(self, query: str, flt: SearchFilter | None = None, top_k: int | None = None) -> list[EvidenceItem]:
        """Embed the query, search Qdrant (with metadata filters) and collapse chunks to documents."""
        vector = self._embedder.embed_query(query)
        k = top_k or self._s.retrieval_top_k
        hits = self._store.search(vector, k * 3, flt)
        items: dict[str, EvidenceItem] = {}
        for h in hits:
            if h.score < self._s.retrieval_min_score:
                continue
            p = h.payload
            if p["doc_id"] in items:
                continue
            meta = {kk: vv for kk, vv in (p.get("metadata") or {}).items() if kk in META_KEYS}
            items[p["doc_id"]] = EvidenceItem(
                doc_id=p["doc_id"], source=p["source"], doc_type=p["doc_type"], title=p["title"],
                excerpt=excerpt_of(p.get("text", "")), timestamp=p.get("timestamp"), url=p.get("url"),
                score=round(h.score, 4), origin="semantic", metadata=meta,
            )
        return list(items.values())[:k]

    def identifiers(self, needles: list[str], source: str | None = None, limit: int = 10) -> list[EvidenceItem]:
        return [evidence_from_doc(d, origin="identifier", score=1.0)
                for d in self._db.find_documents_containing(needles, source=source, limit=limit)]

    def recent(self, flt: SearchFilter, limit: int = 10) -> list[EvidenceItem]:
        docs = self._db.list_documents(
            source=flt.source, doc_types=flt.doc_types, repo=flt.repo, state=flt.states,
            since_ts=flt.since_ts, until_ts=flt.until_ts, limit=limit,
        )
        return [evidence_from_doc(d, origin="recent", score=0.5) for d in docs]
