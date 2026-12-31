# KnowledgeOps AI

An enterprise project-intelligence platform that brings **GitHub** and **Gmail** into one place. Ask questions in natural
language and get answers that are grounded in retrieved evidence, with source citations and an explicit
verification step.

* **Integrations (only these two):** GitHub (personal access token) and Gmail (OAuth 2.0, `gmail.readonly`), both reached
  through **MCP servers** (read-only tools, no write tools exist).
* **RAG:** normalise → chunk → embed → **Qdrant** → semantic search with metadata filters.
* **Multi-agent (LangGraph):** Planner → Retrieval → Analysis → Evidence Verification → Response generation, supervised by
  a Workflow agent (retries, relaxed filters, graceful degradation).
* **LLM:** any model on **OpenRouter** (`LLM_MODEL`, default `openai/gpt-4o-mini`).
* **UI:** React + Vite + Tailwind CSS + Lucide + Recharts, responsive for desktop, tablet and mobile.

> **Honest status.** The code paths for real GitHub, Gmail and OpenRouter are implemented, but they can only be exercised
> with *your* credentials. Automated tests use test doubles for those three external services (see
> [docs/TESTING.md](docs/TESTING.md)); nothing in the application itself is mocked and no statistics are fabricated: with no
> credentials the UI shows empty states and the assistant says that no evidence is available. A real GitHub call with an
> invalid token was exercised end-to-end through the real MCP server (it returns the proper `auth_failed` error).

## Repository layout

```
backend/            FastAPI app (app/), tests (tests/), requirements.txt, run.py
  app/api/          REST routers          app/agents/        LangGraph agents + graph
  app/mcp/          MCP client + servers  app/rag/            chunker, ingestion pipeline, retriever
  app/integrations/ normalisers, OAuth    app/embeddings/    embedding providers
  app/vector_store/ Qdrant wrapper        app/services/      sync, chat, analytics, token store, DB
  app/core/         config, errors, logging, security
frontend/           React app (src/pages, components, layouts, services, hooks, context, test)
docs/               ARCHITECTURE.md, TESTING.md, IMPLEMENTATION_PLAN.md
docker-compose.yml  Qdrant server (optional)
.env.example        every backend setting
```

## Prerequisites

* Python 3.11+ (developed on 3.12), Node.js 20+
* Optional: Docker (for a Qdrant server; otherwise an embedded local Qdrant is used)
* For real data: a GitHub token, a Google Cloud OAuth client, an OpenRouter API key (see below)

## Quick start

```powershell
# 1. configuration
Copy-Item .env.example .env          # then edit .env (see "Credentials")

# 2. backend
cd backend
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt     # Linux/macOS: .venv/bin/python
.venv\Scripts\python.exe run.py                                   # http://localhost:8000  (Swagger UI: /docs)

# 3. frontend (second terminal)
cd frontend
npm install
npm run dev                                                       # http://localhost:5173
```

Run the backend **without `--reload`**: the GitHub/Gmail MCP servers are spawned as stdio subprocesses.
`HOST` / `PORT` environment variables change the bind address (then update `GOOGLE_REDIRECT_URI` and
`VITE_BACKEND_URL`). The Vite dev server proxies `/api` to the backend, so the browser never needs CORS or secrets.

Open <http://localhost:5173>, go to **Settings**, connect your sources, press **Sync**, then use the **AI Assistant**.

### Optional: Qdrant server instead of embedded mode

```powershell
docker compose up -d qdrant        # then set QDRANT_URL=http://localhost:6333 in .env and restart the backend
```
With `QDRANT_URL` empty the backend uses embedded local Qdrant stored in `backend/data/qdrant` (one backend process at a time).

## Credentials

Secrets live only in `.env` (git-ignored) or, for tokens entered in the UI, in an encrypted file on the server.
They are never sent to the browser and are redacted from logs.

### GitHub (read-only personal access token)
1. GitHub → Settings → Developer settings → **Fine-grained token** (recommended): select the repositories, grant
   **read-only** *Contents*, *Issues*, *Pull requests* and *Metadata*. (Classic token: `repo` for private repositories or
   `public_repo` for public ones.)
2. Paste it in **Settings → GitHub → Connect**, or put it in `GITHUB_TOKEN`. It is validated through the GitHub MCP server
   before being stored (encrypted with Fernet in `backend/data`).
3. Optionally limit syncing with `GITHUB_REPOS=owner/repo,owner/other`; otherwise your most recently pushed repositories
   (`GITHUB_MAX_REPOS`) are used.

### Gmail (OAuth 2.0, `gmail.readonly`)
1. [Google Cloud Console](https://console.cloud.google.com/) → create/select a project → **APIs & Services → Library →
   enable the Gmail API**.
2. **OAuth consent screen**: user type *External* (or *Internal* for Workspace), add yourself as a **test user**, add the
   scope `https://www.googleapis.com/auth/gmail.readonly`.
3. **Credentials → Create credentials → OAuth client ID → Web application**; add the authorised redirect URI
   `http://localhost:8000/api/auth/gmail/callback`.
4. Put the client id/secret in `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET`, restart the backend, then use
   **Settings → Gmail → Connect Gmail** (authorisation-code flow with PKCE; only a refresh token is stored, encrypted).
5. Narrow what is indexed with `GMAIL_QUERY` (Gmail search syntax, e.g. `label:project-x newer_than:30d`).

*Disconnect & revoke* in Settings revokes the token at Google and deletes all Gmail data from the knowledge base.
Note: a token supplied through the `GITHUB_TOKEN` environment variable cannot be removed from the UI (remove the
variable); disconnecting still deletes the synced GitHub data.

### OpenRouter (LLM)
Create a key at <https://openrouter.ai/keys> and set `OPENROUTER_API_KEY`; choose a model with `LLM_MODEL`.
Without a key the system still works in a degraded mode: retrieval, analysis and verification run, and the answer is
assembled extractively from verified evidence (the UI labels it as degraded).

### Embeddings
Default: local **FastEmbed** `BAAI/bge-small-en-v1.5` (384-d, downloaded on first use, no key). Set
`EMBEDDING_PROVIDER=openrouter` and `EMBEDDING_MODEL=<model>` to use a hosted embedding model. Changing the model after
data was indexed requires **Knowledge Base → Reset index** and a new sync (the dimension is checked).

## Using the application

| Page | What it does |
|---|---|
| Overview | Totals, 30-day activity chart, contributors, issue/PR states, recent development/discussion/update timelines, integration status. All numbers come from synced data. |
| AI Assistant | Chat with history, suggested questions, loading state, citations (`[E1]` chips + source cards), verified findings, warnings, and one-click daily / weekly / development / email / combined summaries. |
| GitHub Intelligence | Live repositories, commits, issues, PRs, contributors with repository / status / date filters. |
| Gmail Intelligence | Live thread/message search (Gmail syntax + period), conversation summary and important decisions. |
| Knowledge Base | Index statistics, sync, reset, semantic search with source/type/date filters, document browser. |
| Agent Activity | Per-agent status and the step-by-step trace of every run. |
| Evidence & Sources | Evidence (platform, title, excerpt, date, link, verified flag) behind recent answers. |
| Settings | Connect / verify / disconnect GitHub and Gmail, run syncs, system health. |

The top-bar search runs a semantic search over the knowledge base; the **Sync** button fetches the latest data.

### Cross-source intelligence
Records are linked only on evidence: explicit references (`#123`, `Fixes #123`, commit SHAs, issue URLs) are *explicit*
links; shared identifiers plus matching dates/people are *probable*; topical similarity alone is at most *possible* and is
labelled as such. The Evidence Verification agent re-checks every quoted evidence snippet against the stored source
document and flags unsupported claims and conflicts (for example an issue discussed as "open" that is now closed).

## API

Interactive docs: <http://localhost:8000/docs> (Swagger UI) and `/redoc`.

| Group | Endpoints |
|---|---|
| Auth | `POST /api/auth/github/connect`, `POST /api/auth/gmail/connect`, `GET /api/auth/gmail/callback`, `GET /api/auth/status?verify=`, `DELETE /api/auth/{github\|gmail}` |
| GitHub | `GET /api/github/{repositories,commits,issues,pull-requests,contributors}` |
| Gmail | `GET /api/gmail/{messages,threads,summary}` |
| Knowledge | `POST /api/knowledge/sync`, `GET /api/knowledge/{status,search,documents,documents/detail}`, `POST /api/knowledge/reset` |
| Assistant | `POST /api/chat`, `GET`/`DELETE /api/chat/history`, `POST /api/summaries`, `GET /api/evidence` |
| Analytics | `GET /api/analytics/{overview,activity}` |
| Agents | `GET /api/agents/{status,activity}` |
| Health | `GET /api/health` |

Errors always use `{"error": {"code", "message", "details"}}` with a meaningful HTTP status (401 auth, 403 permission,
409 not connected, 422 validation, 429 rate limit, 502/503 upstream, …).

## Security

* Read-only everywhere: Gmail scope `gmail.readonly`; the MCP servers only expose GET-style tools (asserted by tests).
* Secrets only in `.env` / encrypted token store; the child MCP processes receive only the credentials they need.
* Optional `API_AUTH_TOKEN` protects every `/api` route with a bearer token (the OAuth redirect and `/api/health`
  stay open). If you set it, also set `VITE_API_TOKEN` in `frontend/.env` — note that this value is visible to the
  browser, so it suits local/internal use; put real user authentication in front of the app for shared deployments.
* Request bodies and query parameters are validated with Pydantic; unknown server errors never leak details.
* Logs are structured JSON with token redaction and never contain email bodies.
* Disconnect removes credentials **and** every document/vector derived from that source.
* The server binds to `127.0.0.1` by default.

## Testing

```powershell
cd backend;  .venv\Scripts\python.exe -m pytest tests -q          # 98 tests
cd frontend; npm test                                             # 28 tests
cd frontend; npm run build                                        # production build -> frontend/dist
```
Details and what each suite covers (including the 11-step integration flow): [docs/TESTING.md](docs/TESTING.md).

## Deployment notes

* Build the frontend (`npm run build`) and serve `frontend/dist` from any static host / reverse proxy that forwards `/api`
  to the backend, or set `VITE_API_BASE_URL` at build time and add the origin to `CORS_ORIGINS`.
* Run the backend with a single uvicorn worker (`python run.py`) behind HTTPS, persist `backend/data` (SQLite, token store,
  embedded Qdrant) or use a Qdrant server, and set `API_AUTH_TOKEN`, `FRONTEND_URL`, `CORS_ORIGINS` and a production
  `GOOGLE_REDIRECT_URI` (add it in Google Cloud too).

## Known limitations

* Not exercised against live services in this repository's test run: GitHub (beyond rejecting an invalid token), Gmail
  OAuth and OpenRouter. Verify these with your credentials after setup.
* Sync is on-demand (the **Sync** button / API); there is no scheduled background sync.
* Embedded Qdrant allows one process at a time; use the Docker server for multi-process deployments.
* The decision detector is a language heuristic (it is labelled "decision-language heuristic" in findings).
* Single-tenant: one GitHub and one Gmail account per backend instance.
