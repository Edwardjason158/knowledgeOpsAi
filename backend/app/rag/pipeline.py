"""Ingestion: normalised documents -> chunks -> embeddings -> Qdrant (+ registry)."""
from __future__ import annotations

from dataclasses import dataclass

from app.core.config import Settings
from app.core.logging import get_logger, log
from app.embeddings.providers import Embedder
from app.models.document import Chunk, NormalizedDocument
from app.rag.chunker import chunk_document, embedding_text
from app.services.db import Database
from app.vector_store.qdrant_store import QdrantStore

logger = get_logger("rag.ingest")


@dataclass
class IngestStats:
    documents: int = 0
    chunks: int = 0


class IngestionPipeline:
    def __init__(self, settings: Settings, db: Database, store: QdrantStore, embedder: Embedder):
        self._s, self._db, self._store, self._embedder = settings, db, store, embedder

    def ingest(self, docs: list[NormalizedDocument]) -> IngestStats:
        if not docs:
            return IngestStats()
        chunks: list[Chunk] = []
        for d in docs:
            chunks.extend(chunk_document(d, self._s.chunk_size, self._s.chunk_overlap))
        vectors = self._embedder.embed_documents([embedding_text(c) for c in chunks])
        self._store.ensure_collection(len(vectors[0]))
        self._store.delete_docs([d.doc_id for d in docs])  # drop stale chunks of re-synced documents
        self._store.upsert(chunks, vectors)
        self._db.upsert_documents(docs)
        log(logger, 20, "ingested documents", documents=len(docs), chunks=len(chunks), embedder=self._embedder.name)
        return IngestStats(documents=len(docs), chunks=len(chunks))

    def remove_source(self, source: str) -> int:
        self._store.delete_source(source)
        return self._db.delete_documents_by_source(source)

    def reset(self) -> None:
        self._store.reset()
        for source in ("github", "gmail"):
            self._db.delete_documents_by_source(source)
            self._db.clear_sync_state(source)
