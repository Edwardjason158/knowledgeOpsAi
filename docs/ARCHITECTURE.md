# Architecture

```
GitHub API            Gmail API
    │                     │
    ▼                     ▼
┌─────────── MCP integration layer (app/mcp) ───────────┐
│ github_server (stdio)      gmail_server (stdio)       │  read-only tools, JSON envelope {ok,data|error}
│ client.py: McpGateway spawns a server per call/session│  credentials injected into the child env only
└───────────────────────────┬───────────────────────────┘
                            ▼
        Normalisation (app/integrations/*/normalizer.py)  → NormalizedDocument
                            ▼
        Chunking (app/rag/chunker.py)  → Chunk(+metadata, offsets)
                            ▼
        Embeddings (app/embeddings/providers.py)  fastembed | openrouter
                            ▼
        Qdrant (app/vector_store/qdrant_store.py)  + SQLite registry (app/services/db.py)
                            ▲
  question ─► LangGraph (app/agents/graph.py) ─► React dashboard (frontend/)
```

**MCP vs RAG.** MCP is only the *access* path to GitHub/Gmail (sync, live look-ups, connection checks). RAG is the
*knowledge* path (embeddings, Qdrant, retrieval). The Retrieval agent uses RAG first and falls back to live MCP calls only
when a source has nothing indexed.

## Backend modules

| Module | Responsibility |
|---|---|
| `core/` | Settings (`pydantic-settings`), typed errors → HTTP mapping, JSON logging with redaction, bearer-token dependency |
| `mcp/servers/` | Two MCP servers built with the official `mcp` SDK. GitHub: repositories, branches, commits, issues, PRs, comments, contributors, README/docs. Gmail: profile, threads, messages. **No write tools.** Tool results are JSON envelopes because MCP hides exception text from clients. |
| `mcp/client.py` | `McpGateway.session()/call()`: spawns the server over stdio, maps envelope error codes to typed exceptions (auth, permission, rate limit, upstream, …), unwraps task-group exception groups |
| `integrations/` | GitHub and Gmail normalisers (consistent doc shape), Gmail message parsing, Gmail OAuth (auth-code + PKCE, revoke) |
| `models/` | `NormalizedDocument` (id, source, type, title, content, timestamp, url, repo, state, metadata), `EvidenceItem`/`EvidenceBook` (stable `E1…` references) |
| `rag/` | `chunker` (message-boundary aware, overlap, metadata preserved), `pipeline` (idempotent upsert, delete-by-source), `retriever` (semantic + filters, identifier lookup, recency, min score) |
| `vector_store/` | Qdrant wrapper: collection/dimension management, payload filters (source, type, repo, state, time), health, reset |
| `services/` | `token_store` (Fernet), `db` (SQLite: document registry, chats, agent runs, sync state), `integration_service`, `sync_service` (background task with progress), `source_service` (live queries), `analytics_service`, `chat_service` |
| `agents/` | The LangGraph workflow, below |
| `api/routes.py` | Routers grouped by module; `main.py` creates the app, CORS, error handlers, Swagger |
| `container.py` | Composition root; every dependency (gateway, embedder, Qdrant client, LLM factory) is injectable, which is what the tests use |

## Multi-agent workflow (LangGraph)

```
START → planner ─┐
                 ▼
          ┌─ workflow (hub) ◄────────────────────────────┐
          │  decides next step from state                │
          ├──► retrieval ─► workflow ─► analysis ─► workflow ─► verification(findings) ─► workflow
          │                                                                   │
          │                         generation ◄──────────────────────────────┘
          │                             ▼
          └──────────────────────► verification(answer) ─► workflow ─► END
```

All routing goes through the **Workflow agent** node (conditional edges on `state["workflow"]["next"]`).

| Agent | Real work performed |
|---|---|
| **Planner** | Heuristic intent detection (commits/issues/PRs/emails/summary/cross-source), source selection, time window ("last 7 days"), state filters (open/closed), identifier extraction (`#12`, SHAs), repo detection, sub-task decomposition. With an LLM configured it adds focused sub-queries (strict JSON, falls back safely). |
| **Retrieval** | Per sub-task semantic search in Qdrant with metadata filters; recency and identifier look-ups; relaxed-filter retry; **live MCP fallback** for unsynced sources; builds the numbered evidence book with source metadata. |
| **Analysis** | Open/unresolved items with staleness/priority flags, email decisions (heuristic, labelled), activity statistics (computed from data), and GitHub↔Gmail **relationships**. Each finding carries exact quotes from the evidence. |
| **Correlation** (used by Analysis) | Explicit links (issue/PR number, issue URL, commit SHA in an email) → *explicit*; shared identifiers + dates/people → *probable*; topical overlap only → *possible*. Words alone never create a link. |
| **Workflow** | Per-agent attempt counters, retry of transient failures (rate limit/upstream/network), relaxing time/state filters when nothing matched, degraded-mode continuation, final status, decision log. |
| **Evidence Verification** | Phase 1: re-reads every finding's quotes in the stored source documents (`verified` / `partial` / `unsupported`), detects conflicts (e.g. "open" claim vs. now-closed issue) and missing evidence. Phase 2: checks the generated answer — unknown `[E#]` references, identifiers/SHAs that appear in no evidence, uncited specifics — and records warnings. |
| **Generation** | LLM (OpenRouter) answers *only* from the verified evidence block with `[E#]` citations; if the LLM is unavailable/unconfigured, an extractive answer is built from verified findings and the run is marked degraded. |

Shared state (`agents/state.py`) holds the question, plan, evidence, live documents, analysis, verification, answer,
citations, warnings, the workflow record and a per-step trace (agent, status, duration, summary, error) that powers the
**Agent Activity** page.

## Data model

`NormalizedDocument` doc ids are stable (`github:owner/repo:issue:12`, `gmail:thread:<id>`), so re-syncs upsert instead of
duplicating. Every vector payload carries `doc_id, source, doc_type, repo, state, ts, title, url, chunk_index, …`, which
lets any retrieved chunk be traced back to its original GitHub/Gmail object.

## Frontend

`src/context/AppContext` holds integration status and sync progress (polled while a sync runs); `src/services/api.js` is the
only module that talks to the backend; pages are thin and each handles loading / empty / error states.

## Key decisions

* **GitHub PAT, Gmail OAuth** – GitHub access uses a read-only PAT (simplest least-privilege option for a self-hosted tool);
  Gmail requires OAuth 2.0 as specified.
* **Bundled MCP servers** – small, auditable, read-only servers built on the official SDK, so the exposed tool surface is
  exactly what the application needs.
* **FastEmbed default** – local embeddings avoid sending content to third parties and need no key; `retrieval_min_score`
  defaults to 0.45 because this model's cosine scores are compressed (even loosely related text scores around 0.5–0.6),
  so the threshold only drops clearly irrelevant matches; precision comes from metadata filters, identifier look-ups and
  the verification stage. Tune it for your embedding model.
* **SQLite registry beside Qdrant** – cheap exact queries for dashboards/analytics and for verification re-reads.
* **No `--reload`** – MCP servers are child processes.
