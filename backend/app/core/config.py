"""Application configuration, loaded from environment variables / .env (never hardcoded)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(ROOT_DIR / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- App ---
    app_env: str = "development"
    log_level: str = "INFO"
    data_dir: Path = BACKEND_DIR / "data"
    # If set, every /api request must carry "Authorization: Bearer <value>".
    api_auth_token: str = ""
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    frontend_url: str = "http://localhost:5173"
    # Optional Fernet key for encrypting stored tokens; auto-generated into data_dir if empty.
    token_encryption_key: str = ""

    # --- GitHub ---
    github_token: str = ""  # optional env fallback; the UI can also store one
    github_api_url: str = "https://api.github.com"
    github_repos: str = ""  # comma separated "owner/name"; empty => most recently pushed repos
    github_max_repos: int = 5
    github_sync_days: int = 30
    github_max_commits: int = 100
    github_max_issues: int = 100

    # --- Gmail / Google OAuth 2.0 ---
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/auth/gmail/callback"
    gmail_query: str = "newer_than:30d"
    gmail_max_threads: int = 50

    # --- LLM (OpenRouter) ---
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    llm_model: str = "openai/gpt-4o-mini"
    llm_temperature: float = 0.1
    llm_timeout_seconds: float = 60.0

    # --- Embeddings ---
    embedding_provider: str = "fastembed"  # fastembed | openrouter
    embedding_model: str = "BAAI/bge-small-en-v1.5"

    # --- Qdrant ---
    qdrant_url: str = ""  # empty => embedded local Qdrant stored under data_dir/qdrant
    qdrant_api_key: str = ""
    qdrant_collection: str = "knowledgeops"

    # --- RAG ---
    chunk_size: int = 1000
    chunk_overlap: int = 150
    retrieval_top_k: int = 8
    retrieval_min_score: float = 0.45

    # --- Agents ---
    agent_max_retries: int = 2

    mcp_timeout_seconds: float = 120.0

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def github_repo_list(self) -> list[str]:
        return [r.strip() for r in self.github_repos.split(",") if r.strip()]

    @property
    def llm_configured(self) -> bool:
        return bool(self.openrouter_api_key)

    @property
    def google_configured(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)


@lru_cache
def get_settings() -> Settings:
    return Settings()
