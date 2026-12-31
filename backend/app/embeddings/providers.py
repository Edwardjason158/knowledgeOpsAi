"""Configurable embedding providers: local FastEmbed (default) or OpenRouter's embeddings endpoint."""
from __future__ import annotations

import threading
from typing import Protocol

import httpx

from app.core.config import Settings
from app.core.errors import ConfigurationError, EmbeddingError


class Embedder(Protocol):
    name: str

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...
    @property
    def dimension(self) -> int: ...


class FastEmbedEmbedder:
    def __init__(self, model_name: str):
        self.name = f"fastembed:{model_name}"
        self._model_name = model_name
        self._model = None
        self._dim: int | None = None
        self._lock = threading.Lock()

    def _load(self):
        with self._lock:
            if self._model is None:
                try:
                    from fastembed import TextEmbedding

                    self._model = TextEmbedding(model_name=self._model_name)
                except Exception as exc:  # download / ONNX failure
                    raise EmbeddingError(
                        f"Could not load the embedding model '{self._model_name}': {type(exc).__name__}. "
                        "The first run downloads the model, so internet access is required."
                    ) from exc
        return self._model

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._load()
        try:
            return [v.tolist() for v in model.embed(texts)]
        except Exception as exc:
            raise EmbeddingError(f"Embedding generation failed: {type(exc).__name__}") from exc

    def embed_query(self, text: str) -> list[float]:
        model = self._load()
        try:
            return next(iter(model.query_embed([text]))).tolist()
        except Exception as exc:
            raise EmbeddingError(f"Embedding generation failed: {type(exc).__name__}") from exc

    @property
    def dimension(self) -> int:
        if self._dim is None:
            self._dim = len(self.embed_query("dimension probe"))
        return self._dim


class OpenRouterEmbedder:
    def __init__(self, api_key: str, base_url: str, model: str):
        if not api_key:
            raise ConfigurationError("EMBEDDING_PROVIDER=openrouter requires OPENROUTER_API_KEY.")
        self.name = f"openrouter:{model}"
        self._key, self._base, self._model = api_key, base_url.rstrip("/"), model
        self._dim: int | None = None

    def _embed(self, texts: list[str]) -> list[list[float]]:
        try:
            resp = httpx.post(
                f"{self._base}/embeddings",
                headers={"Authorization": f"Bearer {self._key}"},
                json={"model": self._model, "input": texts},
                timeout=60.0,
            )
        except httpx.HTTPError as exc:
            raise EmbeddingError(f"Embedding request failed: {type(exc).__name__}") from exc
        if resp.status_code == 401:
            raise EmbeddingError("OpenRouter rejected the API key for embeddings.")
        if resp.status_code >= 400:
            raise EmbeddingError(f"OpenRouter embeddings error {resp.status_code}.")
        data = sorted(resp.json().get("data", []), key=lambda d: d["index"])
        if len(data) != len(texts):
            raise EmbeddingError("OpenRouter returned an unexpected number of embeddings.")
        return [d["embedding"] for d in data]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), 64):
            out += self._embed(texts[i : i + 64])
        return out

    def embed_query(self, text: str) -> list[float]:
        return self._embed([text])[0]

    @property
    def dimension(self) -> int:
        if self._dim is None:
            self._dim = len(self.embed_query("dimension probe"))
        return self._dim


def build_embedder(settings: Settings) -> Embedder:
    provider = settings.embedding_provider.lower()
    if provider == "fastembed":
        return FastEmbedEmbedder(settings.embedding_model)
    if provider == "openrouter":
        return OpenRouterEmbedder(settings.openrouter_api_key, settings.openrouter_base_url, settings.embedding_model)
    raise ConfigurationError(f"Unknown EMBEDDING_PROVIDER '{settings.embedding_provider}' (use fastembed or openrouter).")
