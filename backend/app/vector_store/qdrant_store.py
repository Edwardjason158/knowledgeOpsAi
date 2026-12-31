"""Qdrant vector store wrapper (server mode via QDRANT_URL, or embedded local mode)."""
from __future__ import annotations

import warnings
from dataclasses import dataclass, field
from typing import Any

from qdrant_client import QdrantClient, models

from app.core.config import Settings
from app.core.errors import VectorStoreError
from app.core.logging import get_logger
from app.models.document import Chunk

logger = get_logger("vector_store")


@dataclass
class SearchFilter:
    source: str | None = None
    doc_types: list[str] | None = None
    repo: str | None = None
    states: list[str] | None = None
    since_ts: int | None = None
    until_ts: int | None = None

    def to_qdrant(self) -> models.Filter | None:
        must: list[models.Condition] = []
        if self.source:
            must.append(models.FieldCondition(key="source", match=models.MatchValue(value=self.source)))
        if self.doc_types:
            must.append(models.FieldCondition(key="doc_type", match=models.MatchAny(any=self.doc_types)))
        if self.repo:
            must.append(models.FieldCondition(key="repo", match=models.MatchValue(value=self.repo)))
        if self.states:
            must.append(models.FieldCondition(key="state", match=models.MatchAny(any=self.states)))
        if self.since_ts or self.until_ts:
            must.append(models.FieldCondition(
                key="ts", range=models.Range(gte=self.since_ts or None, lte=self.until_ts or None)))
        return models.Filter(must=must) if must else None


@dataclass
class ScoredChunk:
    chunk_id: str
    score: float
    payload: dict[str, Any] = field(default_factory=dict)


def build_client(settings: Settings) -> QdrantClient:
    try:
        if settings.qdrant_url:
            return QdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key or None, timeout=30)
        path = settings.data_dir / "qdrant"
        path.mkdir(parents=True, exist_ok=True)
        return QdrantClient(path=str(path))
    except Exception as exc:
        raise VectorStoreError(f"Could not open Qdrant: {type(exc).__name__}: {exc}") from exc


class QdrantStore:
    def __init__(self, client: QdrantClient, collection: str):
        self.client = client
        self.collection = collection
        self._ready_dim: int | None = None

    def _wrap(self, exc: Exception) -> VectorStoreError:
        return VectorStoreError(
            f"Qdrant request failed ({type(exc).__name__}). Is Qdrant running and QDRANT_URL correct?"
        )

    def ensure_collection(self, dim: int) -> None:
        if self._ready_dim == dim:
            return
        try:
            if self.client.collection_exists(self.collection):
                info = self.client.get_collection(self.collection)
                existing = info.config.params.vectors.size  # type: ignore[union-attr]
                if existing != dim:
                    raise VectorStoreError(
                        f"Collection '{self.collection}' uses {existing}-dim vectors but the embedding model "
                        f"produces {dim}. Reset the knowledge base (POST /api/knowledge/reset) and re-sync."
                    )
            else:
                self.client.create_collection(
                    self.collection, vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE)
                )
                with warnings.catch_warnings():  # payload indexes are a no-op in embedded local mode
                    warnings.simplefilter("ignore", UserWarning)
                    for key, schema in (("source", "keyword"), ("doc_type", "keyword"), ("repo", "keyword"),
                                        ("state", "keyword"), ("doc_id", "keyword"), ("ts", "integer")):
                        self.client.create_payload_index(self.collection, key, field_schema=schema)
            self._ready_dim = dim
        except VectorStoreError:
            raise
        except Exception as exc:
            raise self._wrap(exc) from exc

    def upsert(self, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        points = [
            models.PointStruct(
                id=c.chunk_id, vector=v,
                payload={
                    "doc_id": c.doc_id, "chunk_index": c.index, "chunk_total": c.total, "text": c.text,
                    "source": c.source, "doc_type": c.doc_type, "title": c.title,
                    "timestamp": c.timestamp.isoformat() if c.timestamp else None,
                    "ts": int(c.timestamp.timestamp()) if c.timestamp else 0, "url": c.url,
                    "repo": c.metadata.get("repo"), "state": c.metadata.get("state"), "metadata": c.metadata,
                },
            )
            for c, v in zip(chunks, vectors)
        ]
        try:
            for i in range(0, len(points), 128):
                self.client.upsert(self.collection, points=points[i : i + 128])
        except Exception as exc:
            raise self._wrap(exc) from exc

    def delete_docs(self, doc_ids: list[str]) -> None:
        if not doc_ids:
            return
        try:
            if self.client.collection_exists(self.collection):
                self.client.delete(
                    self.collection,
                    points_selector=models.FilterSelector(filter=models.Filter(must=[
                        models.FieldCondition(key="doc_id", match=models.MatchAny(any=doc_ids))])),
                )
        except Exception as exc:
            raise self._wrap(exc) from exc

    def delete_source(self, source: str) -> None:
        try:
            if self.client.collection_exists(self.collection):
                self.client.delete(
                    self.collection,
                    points_selector=models.FilterSelector(filter=SearchFilter(source=source).to_qdrant()),
                )
        except Exception as exc:
            raise self._wrap(exc) from exc

    def reset(self) -> None:
        try:
            if self.client.collection_exists(self.collection):
                self.client.delete_collection(self.collection)
            self._ready_dim = None
        except Exception as exc:
            raise self._wrap(exc) from exc

    def search(self, vector: list[float], top_k: int, flt: SearchFilter | None = None) -> list[ScoredChunk]:
        try:
            if not self.client.collection_exists(self.collection):
                return []
            res = self.client.query_points(
                self.collection, query=vector, limit=top_k,
                query_filter=flt.to_qdrant() if flt else None, with_payload=True,
            )
        except Exception as exc:
            raise self._wrap(exc) from exc
        return [ScoredChunk(str(p.id), p.score, p.payload or {}) for p in res.points]

    def count(self, source: str | None = None) -> int:
        try:
            if not self.client.collection_exists(self.collection):
                return 0
            return self.client.count(
                self.collection, count_filter=SearchFilter(source=source).to_qdrant() if source else None, exact=True
            ).count
        except Exception as exc:
            raise self._wrap(exc) from exc

    def health(self) -> dict[str, Any]:
        try:
            self.client.get_collections()
            return {"ok": True, "points": self.count()}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}"}
