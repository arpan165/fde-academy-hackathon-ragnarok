# TODO.md

Planned scope versus what shipped. Status key: **Done**, **Partial**, **Not started**, **Verify** (planned, build status not confirmed; check the code and tests, then change the label), **v2** (deliberately deferred).

> Before committing: replace every **Verify** with Done, Partial or Not started based on the code and test results.

## 1. Core `/ask` service

| Item | Status | Notes |
| --- | --- | --- |
| `POST /ask` with exact contract (`answer`, `value`, `sources`, `refused`) | Verify | Scorer runs against live URL |
| Code router (ids, decline keywords, role rules) with LLM fallback | Verify | |
| Open-weight LLM chain: Groq primary, OpenRouter fallback, template fallback | Verify | Anthropic must be fully removed |
| Follow-up state per (user.id, conversation_id), 30 min TTL | Verify | D6 |
| Hinglish handling | Verify | D2 |
| Clarifying question on ambiguous requests | Verify | F8 |
| Structured JSON logs (route, tools, latency, refused, redaction counts, no PII) | Verify | |
| `/healthz`, `/readyz` | Verify | |

## 2. Tools and calculator

| Item | Status | Notes |
| --- | --- | --- |
| Read-only SQLite tools: claim, policy, ownership, status, counts, items, surveys, payments, garages, grievances | Verify | B1, B2, C1 |
| Approval authority tool | Verify | B3, E1 |
| Wording version resolver by policy start date | Verify | D1, D5, D7 |
| Payable calculator with trace; B4 = 35970 unit test | Verify | B4 |
| Add-ons, total loss, third add-on claim | Verify | B5, B6, B7 |
| Garage status on a past date | Verify | D4, F3 |

## 3. RAG pipeline

| Item | Status | Notes |
| --- | --- | --- |
| Ingestion of text PDF, DOCX, MD, CSV, XLSX | Verify | |
| Offline OCR for scans and fax, with confidence | Verify | E2, E4, E8, D8 |
| Image rate tables extracted | Verify | E6 |
| Audio transcription with timestamps | Verify | E5 |
| Tracked changes and hidden sheets / formulas | Verify | E10, E11 |
| Unavailable / restricted records, no file silently dropped; `_archive` excluded | Verify | |
| Structure-aware chunking with parent-child links | Verify | |
| Full chunk metadata (status, dates, version, region, access class, relations) | Verify | |
| Data quality gate report | Verify | |
| BM25 + dense embeddings with RRF | Verify | |
| Cross-encoder reranker with timeout fallback | Verify | |
| Circular supersession graph and temporal resolver | Verify | F7, D7 |
| Cross-reference following | Verify | F1 |
| Status filters: draft / proposed / withdrawn / foreign excluded unless asked | Verify | F4, F6 |
| Clause-level citations on every † scenario | Verify | |
| Retrieval eval: Recall@1/5, MRR, citation match, filter errors | Verify | |
| Hidden-variant question set (25+) | Verify | |

## 4. Security

| Item | Status | Notes |
| --- | --- | --- |
| Immutable AuthContext from request user; 401 missing, 403 unknown role | Verify | |
| Ownership resolved from DB; customers refused for others' data, no existence hint | Verify | C4 |
| Authorization before retrieval (rows and chunks filtered by role) | Verify | E7 |
| Central deterministic redaction on evidence and final output | Verify | C5, E4 |
| Full ID numbers masked for every role | Verify | |
| Prompt-injection scrubber and tests (PDF, CSV, DB note, OCR, transcript) | Verify | C6 |
| Read-only DB connection; approvals refused | Verify | C3 |
| Rate limit 100 rpm per user/IP with 429 + Retry-After | Verify | |

## 5. Chatbot

| Item | Status | Notes |
| --- | --- | --- |
| `/chat` UI: sign-in, sign-up, sign-out, role badge, history, loading/error/refusal states, sources, masked notice | Verify | |
| Local auth: bcrypt, signed HttpOnly cookie, seeded synthetic demo users | Verify | |
| `/chat/ask` builds `/ask` payload from session; browser role ignored | Verify | |
| Voice input via Web Speech API with editable transcript | Verify | D9 |

## 6. Deployment and submission

| Item | Status | Notes |
| --- | --- | --- |
| Cloud Run, asia-south1, min 1 / max 1, secrets in Secret Manager | Verify | |
| No secrets in git; `.env.example` | Verify | |
| README with live URL and video link | Verify | |
| PRD.md, DECISIONS.md, EVALUATION.md, SCORECARD.md, TEAM.md | Verify | |
| `eval/` and `screenshots/` filled | Verify | |
| Video 8-10 min, unlisted, opens in private window | Verify | |
| Slides for live demo | Verify | |

## 7. Deferred to v2 (by decision)

- MCP server exposing the same governed tools to any MCP chatbot client.
- **Real authentication.** An identity provider (Google Identity Platform, Firebase Auth or the insurer's SSO) proves who the person is, with a real password, OTP or SSO, instead of the demo form.
- **Account link.** A small user store (Firestore suits Cloud Run) maps each verified login to one `customer_id` or `staff_id`. Linking a new customer needs a check, such as the policy number plus an OTP sent to the phone on the policy.
- **Roles from the server.** The role comes from that link (the staff table for employees), never from a dropdown. The backend already ignores anything the question says about roles; this also stops a user choosing one.
- **Customers created by LaneSure's own systems**, for example when a policy is sold. The claims assistant stays read-only; it never writes customers or claims.
- Hosted vector DB (Qdrant) and Redis for multi-instance scale and shared rate limits.
- Server-side voice transcription route.
- Continuous ingestion for new data rooms, with the data quality gate in CI.
- Human-in-the-loop approval workflow (assistant is read-only today).
- `ASK_API_KEY` protection on public `/ask` for production.
