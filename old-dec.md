# [DECISIONS.md](http://DECISIONS.md)

Key decisions for the LaneSure Claims Evidence Copilot, each with the alternative we rejected and the trade-off we accepted. Constraints that drove them: 12-hour build, the scorer calls only `POST /ask`, amounts must be exact to ₹1, no privacy leaks, free open models only, and hidden scenarios on judging day.

## D1. One modular monolith behind `POST /ask`; MCP as v2

- **Decision:** a single FastAPI service on Cloud Run exposes `POST /ask` with the exact kit contract (`answer`, `value`, `sources`, `refused`). Internally it is split into modules (security, router, tools, retrieval, calculator, composer, guard). The same tool functions can later be exposed as an MCP server for any chatbot MCP client.
- **Rejected:** MCP-first (a chatbot or `/ask` calling tools over MCP), and microservices.
- **Trade-off:** we give up protocol-level interoperability in v1, and in return get the lowest latency, one deploy and no extra network hop on the scored path. MCP stays cheap to add because tools are plain functions taking an `AuthContext`.

## D2. Code router first, LLM tool calling as fallback

- **Decision:** deterministic rules (claim/policy/garage ids, decline keywords, role rules) route most questions to tools. The LLM picks a tool only for questions the rules don't match.
- **Rejected:** letting the LLM select every tool.
- **Trade-off:** less flexibility on unusual phrasings, but more reliable behaviour with free models, about half the LLM calls, lower latency and cost, and predictable declines.

## D3. Amounts, `value` and `sources` come from code; the LLM writes only the answer text

- **Decision:** payable amounts (wording version, depreciation by age and material, labour, consumables add-on, compulsory deductible, caps, total loss) are pure Python functions with a trace, unit-tested against B4 = ₹35,970. Code fills `value` and `sources`.
- **Rejected:** having the LLM compute or cite.
- **Trade-off:** rules must be encoded by hand from the wordings, but results are exact, auditable and can't hallucinate, which is the organizers' explicit requirement.

## D4. Free, open-weight models only

- **Decision:** Llama 3.3 70B on Groq as primary, free Llama/Qwen on OpenRouter as fallback, and a template answer if both fail. Paid APIs (including Anthropic) removed from `/ask`.
- **Rejected:** proprietary or paid models, even where keys were available.
- **Trade-off:** somewhat weaker phrasing and rate limits, mitigated by D2, caching and templates. Complies with the briefing ("free and open source, no paid APIs").

## D5. Offline ingestion with a data quality gate before indexing

- **Decision:** OCR (Tesseract), audio transcription (Whisper) and other heavy extraction run once offline and are committed as derived records with provenance and confidence. Every file yields evidence chunks or an explicit unavailable/restricted record; `_archive` is excluded. The index is built only after quality checks pass (coverage, OCR/audio fidelity on scenario-critical fields, clause parsing, version/status, supersession links, privacy, injection).
- **Rejected:** live OCR/ASR inside the container; indexing raw extraction without checks.
- **Trade-off:** new files need a re-run of the pipeline, but the image stays small, cold starts stay fast, results are reproducible, and nothing is invented when extraction fails.

## D6. Structure-aware chunks with rich metadata

- **Decision:** one clause plus its exceptions per chunk for wordings; one rule change per circular; one section per manual rule; sheet/row/formula for spreadsheets; page/confidence for scans; timestamps for audio. Each chunk carries file, clause, version, status, effective dates, region, authority tier, access class and relations, with parent-child links.
- **Rejected:** fixed-size token windows.
- **Trade-off:** more ingestion work, in exchange for exact clause citations and correct "rule in force" answers.

## D7. In-process hybrid retrieval instead of a hosted vector DB

- **Decision:** BM25 plus dense embeddings fused with RRF, run only after hard metadata filters (role access, status, insurer, policy version, effective date). Optional cross-encoder rerank with a time budget and fallback to the fused order. Cross-references and supersession chains are followed explicitly.
- **Rejected:** Qdrant or another hosted vector DB for ~100 files.
- **Trade-off:** doesn't scale to millions of documents as-is, but has zero ops, no extra cost and lower latency. Qdrant is the named upgrade path for a real insurer.

## D8. Temporal rules are resolved by a graph, not by similarity

- **Decision:** circular relations (supersedes, withdraws, amends, applies_to, cross-references, expires) are stored as a graph and resolved by loss/intimation date, region and claim cause. Drafts, proposed, withdrawn, superseded and other insurers' documents never answer current questions unless asked for comparison.
- **Rejected:** relying on semantic ranking to pick the newest rule.
- **Trade-off:** relations must be parsed and checked, but answers like the circular chain (F7) and the newest wording cap (D7) become deterministic.

## D9. Authorization before retrieval; deterministic redaction twice

- **Decision:** identity and role come from the request's `user` object (as the kit's API defines; the scorer treats it as signed in), turned into an immutable `AuthContext`. Ownership is resolved from the DB (claim -> policy -> customer). Disallowed rows and chunks are never fetched. A central redaction module masks evidence before the LLM and the final response after it.
- **Role rules (from the pack):** customer sees only their own policies and claims; claims executive sees all claims with phone, email and ID numbers masked to the last 4, no SIU; claims manager sees everything including fraud and SIU. Full ID numbers stay masked for every role, because the pack says a full ID number never counts. All roles are read-only; approvals and modifications are refused.
- **Refusals:** `refused: true`, a generic message, empty sources, and no hint that a hidden record exists.
- **Rejected:** retrieve everything and redact at the end; letting the LLM enforce access.
- **Trade-off:** more plumbing (context passed to every tool), but no leak path through prompts, injections, Hinglish, voice or "show the raw JSON" requests.

## D10. Request hardening: 401/403/422 and a 100 rpm rate limit

- **Decision:** missing user, id or role returns 401; an unknown role returns 403; a malformed body stays 422; an unknown customer id returns 200 with `refused: true` so ids can't be probed. A sliding-window limit of 100 requests per minute per user id (IP if absent) returns 429 with `Retry-After`; health checks are exempt; the limit is configurable and can be disabled for scorer runs.
- **Rejected:** no limits; a gateway-level limiter.
- **Trade-off:** in-memory limits only work on one instance (we run max-instances 1); multi-instance would need Redis/Memorystore. Status codes were checked against the scorer so declines that it expects as `200 + refused` stay that way.

## D11. Conversation state keyed by user and conversation id

- **Decision:** a small in-memory state per (user.id, conversation_id): last claim, policy, garage, date, route and the last few turns, expiring after about 30 minutes. Follow-ups fill missing entities from it, and every follow-up is re-authorized.
- **Rejected:** storing and resending full message history to the LLM.
- **Trade-off:** state is lost on restart, which is acceptable for a demo on one instance, and it keeps prompts small and prevents one user hijacking another's conversation.

## D12. Prompt-injection defence

- **Decision:** all document, DB, OCR, transcript and email text is data. Instruction-like lines are flagged and stripped from evidence; the system prompt forbids following retrieved instructions; role and policy logic never read from text (e.g. the planted instruction in CL-26-0001001 is ignored).
- **Trade-off:** occasional over-stripping of legitimate text, accepted for safety.

## D13. Chatbot: lean auth now, Firebase later

- **Decision:** a chatbot UI on the same service calls an authenticated `/chat/ask` wrapper that builds the `/ask` payload from the server-side session; the browser never sends role or user id. Local accounts (bcrypt, signed HttpOnly cookie, seeded synthetic demo users); public sign-up creates only unlinked customers. Voice uses the browser Web Speech API with an editable transcript and goes through the same path.
- **Rejected for now:** Firebase/Identity Platform and server-side transcription.
- **Trade-off:** demo-grade identity store (ephemeral on Cloud Run) instead of a managed IdP, chosen to protect the deadline. Firebase is a documented drop-in behind the `AuthProvider` interface. `/ask` stays public for scorer compatibility, with an optional API-key flag for production.

## D14. Deployment on Cloud Run

- **Decision:** one Docker image (app, derived data, index) on Cloud Run in asia-south1, 2 GiB, min 1 and max 1 instance, secrets in Secret Manager, structured logs without PII. First deployed early and redeployed at every gate.
- **Trade-off:** single instance limits throughput, but removes cold starts during judging and keeps in-memory state and rate limits consistent.

## Deferred (v2 and beyond)

- MCP server exposing the same governed tools.
- Firebase / Identity Platform auth with role custom claims; managed user store.
- Hosted vector DB (Qdrant) and Redis for multi-instance scale.
- Server-side voice transcription.
- Continuous ingestion for new data rooms, with the quality gate as a CI step.
- Human-in-the-loop approval workflow (all roles are read-only today).
