# Testing

## How to run

```powershell
cd backend;  .venv\Scripts\python.exe -m pytest tests -q            # all backend tests (98)
cd backend;  .venv\Scripts\python.exe -m pytest tests -q -m "not slow"   # skip the real-stdio MCP and real-embedding tests
cd frontend; npm test                                               # 28 tests (Vitest + Testing Library)
cd frontend; npm run build                                          # production build
```

## What is real and what is a test double

Test doubles exist **only** inside `backend/tests` and `frontend/src/test`; the application code contains no mock data.

| Component | Backend tests | Why |
|---|---|---|
| Qdrant | real `qdrant-client` in `:memory:` mode (filters, delete, reset, health are real) | Docker daemon is not required |
| MCP servers | **real** stdio MCP subprocess round-trips (tool listing, structured error crossing the protocol); GitHub HTTP calls are intercepted with `respx` in unit tests | no credentials/network needed |
| GitHub / Gmail data | `tests/data.py` – canned MCP-shaped output behind a `FakeGateway` | no credentials |
| Embeddings | deterministic hashed bag-of-words embedder; one `slow` test uses the real FastEmbed model | fast, deterministic |
| LLM | `FakeLLM` (answers from the evidence block, can fail or fabricate on demand) | no OpenRouter key |
| Gmail OAuth consent | the browser step cannot run offline; URL generation, PKCE, state validation, callback error handling and token storage are tested, and the "connected" state is set directly in the integration flow test | – |

**Not covered by automated tests:** a successful login to real GitHub / Google, real Gmail data, real OpenRouter
completions, and visual/browser rendering. A manual smoke test was run against the real backend (Swagger `/docs`, health,
status, empty-state analytics, chat with nothing connected, GitHub connect with an invalid token → real call to
api.github.com through the real MCP server → `auth_failed`) and the Vite dev server proxy.

## Backend suites (`backend/tests`)

| File | Covers |
|---|---|
| `test_processing.py` | Normalisation of GitHub/Gmail data, email parsing, chunking (boundaries, overlap, metadata) |
| `test_rag.py` | Ingestion idempotence, Qdrant filters/delete/reset, semantic + identifier + recency retrieval, min-score, dimension mismatch, real-FastEmbed semantic quality (`slow`) |
| `test_mcp.py` | Read-only tool surface, pagination, HTTP→error-code mapping, network failures, missing token, real stdio MCP sessions, error type preserved across `gateway.call`, credential isolation, token encryption at rest |
| `test_correlation.py` | Explicit/probable/possible relationship levels; similar wording alone is not a link |
| `test_agents.py` | Planner decisions, retrieval (filters, relaxation, live MCP fallback), analysis findings, verification (verified/partial/unsupported, conflicts, fabricated citations), generation (citations, LLM failure → extractive), workflow retry/degrade, full LangGraph runs, agent coordination trace |
| `test_api.py` | Every endpoint group, request validation (422), bearer-token protection, OAuth callback handling, disconnect removes data, error mapping (auth 401, permission 403, rate limit 429, upstream 502, vector store 503, embedding 503), sync progress, chat/history/summaries/evidence, analytics numbers from stored data, agent endpoints, no leakage of internals |
| `test_integration_flow.py` | The 11-step workflow below |

### End-to-end flow (`test_integration_flow.py`)

1. Connect GitHub (`POST /api/auth/github/connect`, token validated via the GitHub MCP tool, stored encrypted)
2. Connect Gmail (stored OAuth result; status shows both connected)
3. Retrieve data from both platforms (`POST /api/knowledge/sync` → background task)
4. Normalise → 5. embed → 6. store in Qdrant (document and vector counts per source asserted; semantic search returns Gmail hits only when filtered)
7. Submit a natural-language query (`POST /api/chat`)
8. Retrieve relevant information (evidence from both sources)
9. Execute the agents (trace: planner → retrieval → analysis → verification ×2 → generation)
10. Generate the answer (grounded, not degraded)
11. Return it with evidence (cited, verified, with URL and excerpt; an *explicit* verified GitHub↔Gmail relationship), then analytics, agent activity and evidence log reflect the run, and disconnecting Gmail removes its documents and vectors

## Frontend suites (`frontend/src/test`)

| File | Covers |
|---|---|
| `app.test.jsx` | Dashboard rendering (stats from API, empty state, error state), navigation (all 8 sections, top-bar search → semantic search, Sync button), responsive layout (desktop sidebar vs. mobile drawer, responsive grid classes), Settings (connect GitHub, Gmail OAuth redirect, missing Google config, disconnect, error display), GitHub and Gmail pages (filters, search, summary) |
| `chat.test.jsx` | Suggested questions, send message, loading indicator, citations + source cards + verification, analysis details, session continuity, error message, "no evidence" state, history restore/clear, summaries |
| `api.test.js` | API client: query strings, JSON bodies, error envelopes → `ApiError`, network errors, DELETE verb, endpoint coverage |

Responsive behaviour is tested through the class contract (`hidden lg:block` sidebar, `lg:hidden` menu button, grid
breakpoints) and the drawer interaction, because jsdom performs no CSS layout; verify visually in a browser at
mobile/tablet/desktop widths.

## Bugs found by testing (fixed)

* Analysis scanned every synced source even when the plan targeted one (Gmail-only summaries listed GitHub evidence).
* A structured tool error (e.g. invalid GitHub token) escaping `McpGateway.call` was wrapped in an `ExceptionGroup` and
  reported as a generic MCP failure (found by the live smoke test; regression test added).
