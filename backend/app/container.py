"""Dependency container: builds and wires every service once (tests can inject fakes)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from qdrant_client import QdrantClient

from app.agents.graph import build_graph
from app.agents.llm import build_llm_factory
from app.agents.state import AgentDeps
from app.core.config import Settings
from app.embeddings.providers import Embedder, build_embedder
from app.integrations.gmail.oauth import GmailOAuth
from app.mcp.client import McpGateway
from app.rag.pipeline import IngestionPipeline
from app.rag.retriever import Retriever
from app.services.analytics_service import AnalyticsService
from app.services.chat_service import ChatService
from app.services.db import Database
from app.services.integration_service import IntegrationService
from app.services.source_service import SourceQueryService
from app.services.sync_service import SyncService
from app.services.token_store import TokenStore
from app.vector_store.qdrant_store import QdrantStore, build_client


@dataclass
class Container:
    settings: Settings
    db: Database
    tokens: TokenStore
    gateway: McpGateway
    embedder: Embedder
    store: QdrantStore
    ingestion: IngestionPipeline
    retriever: Retriever
    integrations: IntegrationService
    sync: SyncService
    sources: SourceQueryService
    chat: ChatService
    analytics: AnalyticsService


def build_container(settings: Settings, *, gateway: McpGateway | Any | None = None, embedder: Embedder | None = None,
                    qdrant_client: QdrantClient | None = None,
                    llm_factory: Callable[[], Any] | None = None) -> Container:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    db = Database(settings.data_dir / "knowledgeops.sqlite3")
    tokens = TokenStore(settings.data_dir, settings.token_encryption_key)
    gateway = gateway or McpGateway(settings, tokens)
    embedder = embedder or build_embedder(settings)
    store = QdrantStore(qdrant_client or build_client(settings), settings.qdrant_collection)
    ingestion = IngestionPipeline(settings, db, store, embedder)
    retriever = Retriever(settings, db, store, embedder)
    deps = AgentDeps(settings=settings, db=db, retriever=retriever, gateway=gateway,
                     llm_factory=llm_factory or build_llm_factory(settings))
    return Container(
        settings=settings, db=db, tokens=tokens, gateway=gateway, embedder=embedder, store=store,
        ingestion=ingestion, retriever=retriever,
        integrations=IntegrationService(settings, tokens, gateway, db, ingestion, GmailOAuth(settings)),
        sync=SyncService(settings, gateway, ingestion, db),
        sources=SourceQueryService(settings, gateway, db),
        chat=ChatService(settings, db, build_graph(deps)),
        analytics=AnalyticsService(db),
    )
