# Implementation plan and checklist

Phases follow the project brief. All items below are implemented; see `TESTING.md` for how each was verified.

| Phase | Deliverables | Status |
|---|---|---|
| 1 Analysis & planning | Empty repository inspected; architecture (`ARCHITECTURE.md`), module boundaries, this checklist | done |
| 2 Frontend | Sidebar + top-bar layout (responsive drawer), 8 pages, charts, chat with citations, API client, Settings flows | done |
| 3 Backend | FastAPI app, 7 router groups, Pydantic validation, bearer-token protection, typed errors, JSON logging, Swagger | done |
| 4 MCP | GitHub and Gmail MCP servers (read-only), stdio client/gateway, credential injection, error mapping, connection status | done |
| 5 RAG | Normalisation, chunking, embeddings (FastEmbed/OpenRouter), Qdrant store with filters, semantic + identifier retrieval | done |
| 6 Agents | Planner, Retrieval, Analysis (+correlation), Workflow, Evidence Verification, Generation, LangGraph graph | done |
| 7 Integration | Chat/summaries/evidence APIs wired to the UI; citations; cross-source relationships | done |
| 8 Testing & docs | 98 backend + 28 frontend tests, integration flow, README, ARCHITECTURE, TESTING | done |

## Not done / next steps

* Verify with real credentials: GitHub PAT, Google OAuth consent, OpenRouter completions (see README → Credentials).
* Scheduled background sync (currently on-demand).
* Multi-user support (per-user token storage and authentication).
* Code-splitting the frontend bundle (≈ 680 kB minified, mostly Recharts).
* Browser-level (Playwright) responsive and accessibility tests.
