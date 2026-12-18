# Infrastructure

The assistant is **one container on Google Cloud Run**. Everything it needs to answer (the claims database, the
document index, the vector store and the models) is inside that container; the only network calls at request time
go to the LLM providers. See [architecture.png](architecture.png) for the request path.

## Where the vector database is

**Qdrant in embedded (local) mode, inside the app process.** `qdrant-client` runs Qdrant in-process and stores the
collection as files under `index/qdrant/` in the container (948 chunks × 384 dimensions, about 4 MB). There is no
Qdrant server to run, secure or keep alive. Each point carries the chunk's metadata as payload (status, role,
wording version, access class, insurer, dates, region, cause, claim number, citation); the hard metadata filters run
before the vector search, and the search is restricted to the allowed points.

The index is rebuilt from `data/` and `derived/` at every image build (`Dockerfile` → `build_index`), so there is
nothing to migrate or back up. At startup the app loads it; if the dense index is missing or failed to build, it
is rebuilt, and if Qdrant or the model cannot load at all, retrieval falls back to BM25 only.

## Google Cloud (project `analog-bot-340019`, region `asia-south1`)

| Component | Used for | Settings |
|---|---|---|
| **Cloud Run** service `fde-academy-hackathon-ragnarok` | Runs the container, public HTTPS URL (API at `/`, chat UI at `/ui/`) | min = max = 1 instance, 2 GiB, 1 vCPU, 3600 s timeout (caps a UI WebSocket session; `/ask` itself answers in seconds), unauthenticated |
| **Cloud Build** | Builds the image from the `Dockerfile` on `gcloud run deploy --source .` (~10–15 min: model download + index build) | — |
| **Artifact Registry** | Stores the built images | repository `cloud-run-source-deploy` |
| **Secret Manager** | `openrouter-api-key`, `anthropic-api-key`, `siu-pdf-password` (Groq key not yet stored there), injected as env vars | readable by the Cloud Run runtime service account only |
| **Cloud Logging** | One JSON line per request (route, tools, chunk ids, provider, latency, refused) from stdout | default retention |

## Inside the container

| Component | Technology | Notes |
|---|---|---|
| HTTP API | FastAPI + uvicorn | `POST /ask`, `GET /health`, `GET /readyz`, `/docs` |
| Chat UI | Streamlit (`ui/streamlit_app.py`), child process on `127.0.0.1:8501` | `/ui/` reverse-proxied by `app/ui_proxy.py` (HTTP + the `/ui/_stcore/stream` WebSocket); calls `POST /ask` over loopback, so identity, rate limits and redaction stay in the API. Browser voice input (Web Speech API, needs HTTPS). `UI_ENABLED=false` turns it off |
| Claims database | SQLite file `data/database/lanesure_claims.db` | opened `mode=ro` + `query_only`; parameterised SELECTs only |
| Vector store | Qdrant embedded (`qdrant-client` local mode) | `index/qdrant/` |
| Keyword index | `rank_bm25`, in memory | built from `index/chunks.jsonl` at startup |
| Rule graph | `index/relations.json` | withdraws / replaces / amends / cross-references |
| Embedding model | `BAAI/bge-small-en-v1.5` (ONNX, fastembed) | CPU, baked into the image |
| Reranker | `Xenova/ms-marco-MiniLM-L-6-v2` (ONNX, fastembed) | CPU, ~150–200 ms per question |
| Conversation memory | Python dict | per process, same user only, 6 h TTL |
| LLM response cache | Python dict | per process |

## External services at request time

| Order | Provider | Model | Key |
|---|---|---|---|
| 1 | Anthropic Claude API (paid) | `claude-opus-5-5` (`CLAUDE_MODEL`) | `ANTHROPIC_API_KEY` |
| 2 | Groq (free tier) | `openai/gpt-oss-120b` (`GROQ_MODEL`) | `GROQ_API_KEY` |
| 3 | OpenRouter (free models) | Nemotron 3.5 Lightning, Gemma 4 31B, Nemotron 3.5 Super | `OPENROUTER_API_KEY` |
| 4 | — | template answer built from the top chunk | — |

Claude is first because, on the scenario set, the free models let the manual override the policy wording (F2) and
Groq's free tier rate-limited mid-run (108 vs 110 points). `LLM_CHAIN` overrides the order.

The LLM never computes amounts, counts, dates or approvers; those come from code. A provider that rate-limits is
cooled down (60 s; 30 min after a daily-cap error).

## Request security (`app/security/`)

| Check | Where | Result |
|---|---|---|
| Missing `user`, blank `user.id`, missing `user.role` | `identity.py` (FastAPI dependency) | 401 `{"error": "unauthenticated", ...}` |
| Role not `customer` / `claims_executive` / `claims_manager` (case and spaces normalised, no aliases) | `identity.py` | 403 `{"error": "forbidden", "detail": "unknown role"}` |
| Customer id not in `customers`, or staff id not in `staff` with that role | `app/core/auth.py` | 200 `refused: true`, "I can only help with policies and claims linked to your account." |
| Another person's claim | tools, before data is read | 200 `refused: true`, empty sources, same reply whether the claim exists or not |
| Missing question, wrong types | FastAPI validation | 422 |
| More than `RATE_LIMIT_RPM` (default 100) requests in 60 s per `user.id` (else per client IP, first `X-Forwarded-For` hop) | `ratelimit.py` (ASGI middleware on `/ask`, `/chat/ask`) | 429, `Retry-After`, `{"error": "rate_limited", ...}` |

The frozen `AuthContext` is built once per request and passed to the router, tools, retrieval, calculator, composer
and guard; nothing reads the role from anywhere else, and text in the question cannot change it. Health endpoints
(`/health`, `/healthz`, `/readyz`) are never limited. The scorer sends requests one at a time (36 at most per user
id per run), so it stays under the limit; `RATE_LIMIT_ENABLED=false` switches the limiter off. The limiter keeps its
counters in memory: correct for one instance; several instances would need Redis / Memorystore.

## Offline (a laptop, not deployed)

`python -m app.rag.extract` reads scans, images and audio once and writes `derived/*.json` (committed to git):
Tesseract + Poppler (OCR), faster-whisper `small` (the helpline recording), Claude vision (the handwritten field note).
The container only reads these files.

## Not used

Cloud SQL, a managed vector database, Redis / Memorystore, GPUs, a separate load balancer, a VPC connector.

## Why exactly one instance

1. **Embedded Qdrant takes a file lock**: only one process may open `index/qdrant/`.
2. **Conversation memory, the LLM cache and the rate limiter are in process memory**: a follow-up question on another
   instance would not see the first one.

To scale out: move Qdrant to a Qdrant server or Qdrant Cloud, and memory, cache and rate-limit counters to Redis
(Memorystore) or Firestore. At ~950 chunks and hackathon traffic, one instance with min-instances 1 is enough and
avoids cold starts.

## Deploy

```bash
gcloud run deploy fde-academy-hackathon-ragnarok --source . --region asia-south1 --memory 2Gi --cpu 1 \
  --min-instances 1 --max-instances 1 --timeout 3600 --allow-unauthenticated \
  --set-secrets OPENROUTER_API_KEY=openrouter-api-key:latest,ANTHROPIC_API_KEY=anthropic-api-key:latest,SIU_PDF_PASSWORD=siu-pdf-password:latest
```

The same deploy ships the UI: open `https://<service-url>/ui/`. A UI session reconnects automatically when Cloud Run
closes its WebSocket at the timeout.

`app/.env`, the local virtualenv and `index/` are excluded from the upload by `.gcloudignore` (which includes
`.gitignore`).
