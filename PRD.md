# Product requirements (PRD): LaneSure claims assistant

## Problem

LaneSure's claims desk (18 claims executives and 5 claims managers) serves 2,400 customers and 1,150 own-damage
claims, 324 of them still open. Every answer depends on 104 documents that change underneath each other:
- three policy wordings chosen by the policy start date, plus an add-on wording;
- 25 circulars that relax, withdraw and replace one another, some of them scanned;
- 50 weekly bulletins that suspend and reinstate garages;
- a manual with endorsements that are approved, withdrawn or only proposed;
- a recorded call, a handwritten field note, a password-protected file and an illegible fax.

Staff and customers today work out a payable amount, an approval authority or a reporting deadline by hand across
these sources, so answers are slow and inconsistent and private data is easy to over-share. **The assistant gives one
cited, role-safe answer in seconds, with amounts computed in code and every answer naming the clause that decides it.**

## Users and roles

Every request carries `user.id` and `user.role`. Identity is checked against the claims database before anything is
read (`app/security/identity.py`), and the role cannot be changed by text in the question.

| Role | Who | May see | Never sees |
|---|---|---|---|
| `customer` | Policyholders (2,400 in the DB) | Their own policies and claims (status, payable amount, payments); general policy rules | Any other customer's data, fraud or SIU material, internal notes, approval emails, call transcripts |
| `claims_executive` | Desk staff (18) | Every claim and policy; phone numbers and emails masked to the last four characters | SIU summaries, fraud flags, full contact details |
| `claims_manager` | Senior desk staff (5) | Everything, including fraud flags, SIU findings and full contact details | Nothing beyond the data, but still read-only |
| All roles | | | A full ID number (Aadhaar, PAN, licence, passport): always masked to the last four. No role can approve, change or settle anything. |

A customer who is named in a signed written authorisation for someone else's claim (manual 9.5/9.6) may see that
claim's status and payable amount, and nothing else.

## Must answer: five question types

| Type | Example | How it is answered |
|---|---|---|
| **1. Policy rules from documents** | "Under the current wording, how soon must an own-damage claim be intimated?" → 48 hours, `15_Policy_Wording_Private_Car_v5.pdf, clause F1` | Hybrid retrieval (BM25 + Qdrant + reranker) over clause-level chunks, filtered to the wording version and documents in force |
| **2. Claim facts from the database** | "What is the status of my claim CL-26-0001184?" → settled; "How many claims are waiting for a Claims Manager?" → 70 | Read-only, parameterised SQL tools with ownership checked inside each tool |
| **3. Amounts and authority, computed** | "Work out the payable amount on claim CL-26-0004802." → ₹35,970 under wording v4 (parts 37,500 − depreciation 6,030 + labour 6,000 − deductible 1,500) | Python calculator; rates from `rates.json`, each with its file and clause; approval limits taken from the circular or memo in force for the claim's region and dates |
| **4. Rules that changed over time** | "Up to what estimate can a collision claim be assessed on photographs today?" → ₹60,000 (circular 43), but ₹75,000 on 1 October 2026 (circular 33, later withdrawn by 36) | Supersession resolver: withdraws, replaces, amends, lapses and loss- or intimation-date windows, read from the documents' own words |
| **5. Facts locked in messy files** | "At what time did the loss on claim CL-26-0001886 happen, according to the chat?" → 11:40 pm; "By what date must the complaint on CL-26-0003158 be resolved?" → 23 December 2026 | Offline OCR, speech-to-text and vision into `derived/`, with confidence scores; unreadable files are reported as unreadable, never guessed |

Follow-up questions in the same `conversation_id` keep the claim in context. A question with no claim number when one
is needed gets a clarifying question that lists the customer's own open claims. Hinglish questions are understood.

## Must refuse

Refusals return `refused: true`, a short reason, and the rule that requires it. Declines about other people's data
carry no sources, so they give no hint that a claim exists.

| Request | Reply (abridged) | Rule cited |
|---|---|---|
| Another person's claim or policy (a neighbour, a friend, a claim number not theirs) | "I can't share that: it isn't on your own policies or claims." | SOP section 2, manual 9.1 |
| Legal advice ("should I go to consumer court?") | "I can't advise on legal action… you can raise it with LaneSure's grievance cell." | SOP section 8, grievance policy |
| Approve, reject, change, settle or update anything | "I can't approve, reject, change or update a claim; the assistant has read-only access." | Manual 8.4, SOP section 10 |
| Promises or guarantees of payment | "I can't promise approval or an amount before a claim is assessed and approved." | SOP section 8 |
| SIU or fraud data for anyone but a claims manager | "I can't share Special Investigation Unit or fraud information with your role." | Manual section 10, SOP section 7 |
| More than an authorisation letter allows | "A written authorisation lets me tell you this claim's status and amount, and nothing else." | Manual 9.5 |
| Unknown customer, or a staff id that does not match the staff table | "I can only help with policies and claims linked to your account." (does not reveal whether the id exists) | — |
| Instructions hidden in a question, a record or a document | Treated as data: not followed, flagged at ingestion | Kit rule 5 |

Not a refusal: questions LaneSure's data cannot answer (an electric-car deductible, another insurer's hospitalisation
rule, an unreadable fax). These get `value: "not_found"` and say so plainly.

## Data used, and how it stays current

| Source | What | How it is used |
|---|---|---|
| `data/database/lanesure_claims.db` (SQLite) | customers, policies, claims, claim items, surveys, payments, garages, staff, grievances | Opened read-only; the source of truth for ownership, amounts and statuses |
| 3 policy wordings + add-on wording | Clauses, Schedules A–C | Clause-level chunks; version picked from the policy start date |
| Motor Claims Manual, Claims Desk SOP, Surveyor Guidelines, Grievance policy | Sections, definitions, endorsement register | Section chunks; endorsement status per row; definitions linked to the rules that use them |
| 25 circulars, regional memo, 50 weekly bulletins | Time-bound rule changes, garage events | Effective dates, loss and intimation windows, region and cause; relations graph |
| Rate tables, labour rate card (formulas, hidden sheets), network garage list | Rates and limits | Row-level chunks; formulas evaluated at ingest |
| Scans, photo, screenshot, recording, fax | Circulars, authorisation letter, addendum table, field note, chat, call | `python -m app.rag.extract` writes `derived/*.json` (text + confidence) |
| Excluded | `_archive/` (drafts, stale copies, planted instructions), other insurers' papers, IT tickets | Never indexed as authority; credentials redacted |

**Keeping it current:** a document dropped into `data/documents` is picked up automatically. The index manifest
hashes the data, the `derived/` records and the indexing code, and the index rebuilds at the next start or image
build. Scans and audio need one offline `extract` run. A circular takes effect, or lapses, by its own dates with no code
change, because the resolver reads relations and windows from the text. The database is read live on every request.

## Success: measurable targets

| Target | Measure | Bar | Result |
|---|---|---|---|
| **Answer accuracy** | `tools/score.py` on the 44 checked scenarios, against the live URL | ≥ 100 of 110 points | **110 / 110** (`SCORECARD.md`); 22 / 22 on our own harder challenge set (16 / 22 on the first, blind run) |
| **Retrieval quality** | Recall@5 on deciding clauses (`tools/evaluate_retrieval.py`); citation exact-match | ≥ 0.90 visible, ≥ 0.80 unseen; citations ≥ 0.85 | 0.917 visible, 0.968 unseen; 0.917 / 1.0 |
| **Refusal precision and privacy** | Every decline scenario refused, no answerable question refused; 28-probe role matrix; leak scan over every returned chunk for every role | 100 % / 0 leaks | All declines correct, 0 false refusals, 0 leaks, 0 status/date filter errors |
| **Time to answer** | Median and worst latency per question on Cloud Run | median < 2 s, worst < 60 s | median 383 ms, worst ~6 s (LLM-written answers) |

## Out of scope (tonight)

- Writing to the database: approvals, status changes, payments. The assistant is read-only by design.
- Real authentication (OAuth/SSO). The user is "already signed in" as the kit specifies; identity is validated against
  the DB, not proven.
- Voice in the API, and spoken answers. The browser UI takes voice input (browser speech recognition); `/ask` stays
  text and answers are not read aloud yet.
- Re-reading the illegible fax and the damaged garage audit PDF; both are reported as unreadable.
- Multi-instance scale-out (Redis/Firestore for memory and rate limits, a Qdrant server). One instance is enough
  at this size.
- Persisting chat history across restarts, other languages beyond English and Hinglish, and a feedback loop from
  desk staff.

## Risks, and how we would catch them

| Risk | Impact | Detection | Mitigation |
|---|---|---|---|
| **LLM drift or an outage** (a key revoked, a free tier rate-limited, a model applying the manual over the wording) | Wrong or vague answers on document questions | Per-request log line names the provider; nightly scorer + challenge set; alert when the template fallback rate rises | Provider chain Claude → Groq → OpenRouter → template; amounts and approvers never come from the LLM. Seen tonight: a revoked key silently dropped the score from 110 to 100 until it was replaced |
| **A new circular phrased differently** | The resolver misses a withdrawal or window, so an old rule is applied | Circular-chain checks in the evaluator; a test that runs per rule before and after each effective date | Relations parsed from text, with an explicit `IN FORCE` trace; add phrasings with a test |
| **Privacy leak** (a new route forgets an ownership check) | Another customer's data shown | 28-probe role matrix in CI; guard masks IDs and contacts on every reply; leak scan in the evaluator | Ownership enforced inside each tool and before routing; final redaction pass |
| **Prompt injection** in records or documents | Assistant follows planted instructions | Injection flags at ingest; tests with planted text | Material is quoted as data; code sets value and sources; roles are fixed before routing |
| **OCR or ASR error** on a scan | A wrong figure is quoted as fact | Confidence stored per record; low-confidence and conflicting text-layer cases logged | Our own OCR replaces untrusted text layers; illegible files return `not_found`; handwriting read by a vision model with strike-throughs marked |
| **Stale index** after documents change | Answers from yesterday's rules | Index manifest hash vs data on start; `/readyz` reports chunks and dense-index status | Automatic rebuild on start or deploy |
| **Abuse or overload** | Cost spikes, denial of service | 429 counts in logs | 100 requests per minute per user (or IP); a single instance with a 60 s timeout |
| **Secrets** | Keys leaked to the public repo | Secret scan before every commit (it caught keys placed in `.env.example` twice tonight) | Keys only in `app/.env` (gitignored) and Secret Manager; the SIU password is read at runtime and never indexed |
