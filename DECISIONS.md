# Decisions: how we built a claims assistant that refuses to guess

> **Read this first.** This is the story of the choices behind the LaneSure Claims Evidence Copilot, written for the people who will judge them. Each section starts with the question we actually faced at 2 AM, the options on the table, what we picked, and what we gave up.

---

## The problem, and why it is harder than it looks

LaneSure, a motor insurer, handed us what every real client hands over: about 100 files. Some are clean policy wordings. Some are scanned, faxed, handwritten or recorded. Some contradict each other. Some belong to a different insurer. A few are planted to make an AI say something it shouldn't.

On top of that sits a claims database with real money in it, and three kinds of people asking questions:

| Who asks | What they may see |
| --- | --- |
| **Customer** | Only their own policies and claims |
| **Claims executive** | Every claim, with phone and ID numbers masked |
| **Claims manager** | Everything, including fraud and SIU findings |

The assistant is scored on 45 scenarios, and then on questions nobody has seen yet. One wrong rupee, one leaked phone number, or one confident answer from a withdrawn circular is enough to lose the point and the client's trust.

So the real question was never "how do we build a RAG chatbot?" It was:

> **How do we build something an insurer would trust with money and personal data, in 12 hours, on free models?**

Everything below follows from that.

---

## The shape of the system

```mermaid
flowchart LR
    U[Customer / Executive / Manager<br/>or the scorer] -->|POST /ask| G[Identity & role check<br/>401 / 403 / 429]
    G --> R{Code router}
    R -->|decline| D[Refusal templates<br/>refused: true]
    R -->|claim, approver, garage| SQL[(SQLite<br/>read-only)]
    R -->|payable| C[Calculator<br/>pure Python]
    R -->|policy / document| RAG[Hybrid retrieval<br/>filters first]
    R -->|unclear| L1[LLM picks a tool]
    SQL --> E[Evidence set]
    C --> E
    RAG --> E
    L1 --> E
    E --> M1[Redact evidence by role]
    M1 --> W[LLM writes the answer text]
    W --> M2[Final guard:<br/>redact again, check citations,<br/>check refused]
    D --> M2
    M2 -->|answer, value, sources, refused| U
```

One service, one public endpoint, a handful of modules with hard boundaries. The LLM appears in exactly two boxes, and both have a non-LLM fallback.

---

## Decision 1: Should the LLM run the show?

**The question.** The fashionable design is an agent: give the model every tool and let it decide. Ours sounded like that at first: an MCP server with every function, plugged into any chatbot.

**The options.**
1. LLM-first agent over MCP.
2. LLM tool calling inside a normal API.
3. Code decides first; the LLM handles only what code can't classify.

**What we chose.** Option 3, with MCP kept for version 2.

**Why.** Free open models are good writers and unreliable dispatchers. A claim number like `CL-26-0004802` or a phrase like "approve this claim" doesn't need intelligence to route; it needs a regular expression that is right every time. Routing in code halves the LLM calls, removes a whole class of errors, and makes declines predictable. MCP is still the right long-term shape, so every tool is a plain function that takes an `AuthContext`. Exposing them over MCP later is a wrapper, not a rewrite.

**What it cost.** Unusual phrasings fall to the slower LLM path. We accept that.

---

## Decision 2: Who is allowed to do arithmetic?

**The question.** Scenario B4 asks what LaneSure pays on a claim. The right answer is ₹35,970, and the scorer allows ₹1 of error.

```
  Parts                         37,500
  Wear and tear (depreciation)  -6,030   metal 10% at 24 months, plastic mirror 40% (wording v4)
  Labour                        +6,000
  Consumables                        0   1,800 claimed, no Consumables add-on
  Compulsory deductible         -1,500   1,462 cc engine
  ─────────────────────────────────────
  Payable                       35,970
```

**What we chose.** The LLM never calculates. A pure Python calculator picks the wording version from the policy start date, applies depreciation by age and material, add-ons, deductibles, caps and total-loss rules, and returns the amount with a step-by-step trace. Code fills `value` and `sources`. The LLM only explains the result in words.

**Why.** Language models slip on sums, and an insurer can't ship "usually right" payouts. This was also the organizers' explicit rule.

**What it cost.** We hand-encoded rules from the wordings. Every rate in the calculator points back to the file and clause it came from.

---

## Decision 3: How do you read 100 messy files without inventing anything?

**The question.** Half the data room isn't text. If OCR fails on a fax, the easy path is to let the model "read" it anyway. That is exactly how hallucinations get in.

**What we chose.** A pipeline that runs offline, writes everything it extracts to disk with provenance and confidence, and is checked before anything is indexed.

```mermaid
flowchart TD
    A[data/ about 100 files] --> T[1. Triage<br/>type, trust, access level,<br/>decoy or real]
    T --> X[2. Extract by type<br/>PDF text, OCR, audio, DOCX tracked changes,<br/>XLSX formulas and hidden sheets]
    X --> CL[3. Clean<br/>normalise money, dates, ids<br/>strip planted instructions]
    CL --> CH[4. Chunk by structure<br/>one clause + its exceptions<br/>one circular rule change]
    CH --> MD[5. Metadata<br/>version, status, effective dates,<br/>region, access class, relations]
    MD --> Q{6. Data quality gate}
    Q -->|pass| I[Index: BM25 + embeddings<br/>+ relation graph]
    Q -->|fail| K[Known gap:<br/>answer 'not available',<br/>never guess]
```

**The quality gate** is the part we're proudest of. Before trusting the index we check: every file produced evidence or an explicit "unreadable / restricted" record; scenario-critical fields from scans and recordings match the originals; clauses were parsed; every wording and circular has a version, status and effective date; supersession links resolve; no full phone or ID number survives in display text; no planted instruction made it into a chunk.

**Why.** Retrieval quality is capped by ingestion quality. Measuring it separately tells us whether a wrong answer is a search problem or a data problem, which is the first question any FDE asks on a real deployment.

**What it cost.** Adding a file means re-running the pipeline. In return, the container stays small, startup is fast, and the system honestly says "I can't read this fax" instead of making something up.

---

## Decision 4: Do we need a vector database?

**The question.** Everyone reaches for one. We have about 100 files, which become a few thousand chunks.

**What we chose.** In-process hybrid search: BM25 for exact things (claim ids, clause numbers, "IDV") and small dense embeddings for paraphrases and Hinglish, fused with Reciprocal Rank Fusion, then an optional reranker with a time budget that falls back to the fused order if it's slow.

The order matters more than the models:

```
question ─► hard filters ─► search ─► follow links ─► rerank ─► top 6 with citations
            role access      BM25       cross-refs      cross-encoder
            status in force  + dense    supersession    (1.5 s budget,
            policy version   (RRF)      chain           fallback)
            effective date
```

Filters run **before** ranking. A draft, a withdrawn circular or an SIU file is never in the candidate set, so no clever similarity score can promote it.

**Why.** Zero infrastructure to run, no extra cost, lower latency. Qdrant is the named upgrade path when a real insurer brings a million documents.

---

## Decision 5: Which rule is in force?

**The question.** Circulars change the rules over time. One raises a photo limit, a later one withdraws it, a third raises it again for collisions only from a specific date. Semantic search will happily return whichever sounds most relevant.

**What we chose.** Relations between documents (supersedes, withdraws, amends, applies to, cross-references, expires) are stored as an explicit graph. A resolver walks it using the loss date, region and claim cause, and returns the rule in force plus the chain that got there, as citations.

```mermaid
flowchart LR
    C33[Circular raises<br/>photo limit] -->|withdrawn by| C36[Circular withdraws it]
    C36 -->|later| C43[Circular: new collision<br/>limit from a set date]
    Q[Question with a loss date] --> RES{Resolver}
    RES -->|before the date| C36
    RES -->|on or after| C43
```

Drafts, proposed endorsements and another insurer's wording answer only when someone explicitly asks about them.

**Why.** Time-dependent rules are deterministic, so the answer should be too.

---

## Decision 6: Where does privacy live?

**The question.** The common pattern is "retrieve everything, ask the model to be careful, redact at the end." One prompt injection and that falls apart.

**What we chose.** Authorization before retrieval, redaction twice, and no role decision ever made by the model.

```
              Own data   Other customers   All claims   Phone / email   ID numbers   Fraud / SIU   Write / approve
Customer         ✓            ✗                ✗             own only        last 4         ✗              ✗
Executive        ✓            ✓                ✓             last 4          last 4         ✗              ✗
Manager          ✓            ✓                ✓             full            last 4         ✓              ✗
```

- Identity comes from the request's `user` object and becomes an immutable `AuthContext`. Ownership is looked up in the database (claim → policy → customer), never inferred from names or text.
- Rows and chunks a role can't see are never fetched.
- Evidence is redacted before the LLM sees it, and the final JSON is redacted again.
- Full ID numbers are masked for every role, managers included, because the brief says a full ID number never counts.
- A refusal returns `refused: true`, a neutral message and no sources, so it doesn't confirm a hidden record exists.
- Text inside documents is data. The planted instruction in claim CL-26-0001001 is ignored, and so are "I'm a manager now" and "show me the raw JSON".

**What it cost.** More plumbing: every tool takes the context. Worth it: there is no path from a prompt to a leak.

---

## Decision 7: How hard should the front door be?

**What we chose.**

| Situation | Response |
| --- | --- |
| No user, id or role | 401 |
| Role not one of the three | 403 |
| Malformed body | 422 |
| Customer id unknown | 200 with `refused: true` (so ids can't be probed) |
| More than 100 requests a minute per user | 429 with `Retry-After` |

We checked these against the scorer first, so nothing the scorer expects as a polite refusal turns into an error code. The limiter is in memory, which works because we run one instance; Redis is the multi-instance answer.

---

## Decision 8: How does a follow-up know what "it" means?

**What we chose.** A small state per (user, conversation id): last claim, policy, garage, date and the last few turns, expiring after 30 minutes. A follow-up like "which garage has it?" borrows the claim number from that state, then goes through authorization again.

**Why not keep the whole chat history?** It bloats prompts and leaks across users. Keying by user as well as conversation id means one person can't borrow another's conversation.

---

## Decision 9: Which models, and what if they fail?

**What we chose.** Open-weight only: Llama 3.3 70B on Groq, free Llama or Qwen on OpenRouter as backup, and a template answer if both fail. Paid APIs were banned by the organizers and removed from the request path.

**Why.** Compliance, zero token cost, and because Decisions 1 and 2 already keep the model away from the parts that must be exact.

---

## Decision 10: What about a real chat experience?

**What we chose.** A chatbot on the same service with sign-in, role badge, sources under every answer, a "some details were masked" notice, and a microphone that uses the browser's speech recognition with an editable transcript. The browser never sends a role; the server builds the `/ask` request from the session.

**What we deliberately didn't do tonight:** a managed identity provider. Local accounts with hashed passwords and signed cookies sit behind an interface that Firebase or Identity Platform can replace without touching anything else.

---

## Decision 11: Where does it run?

One Docker image on Cloud Run (asia-south1), 2 GiB, minimum one instance so judges never hit a cold start, maximum one so memory and limits stay consistent, secrets in Secret Manager, logs with no personal data. We deployed the skeleton in the first hours and redeployed at every gate, so deployment was never a last-minute risk.

---

## What we'd build next (v2)

1. **MCP server** over the same governed tools, so any internal agent or chatbot can use them with the same permissions.
2. **Real identity**: Identity Platform, Firebase Auth or the insurer's SSO, with OTP or SSO instead of the demo form.
3. **Account linking**: a Firestore user store mapping each login to one customer or staff id, linked through a policy number plus an OTP to the phone on the policy.
4. **Roles from the server only**, from that link and a staff table, never chosen by the user.
5. **Customers created by LaneSure's own systems** when a policy is sold. The assistant stays read-only.
6. **Scale**: Qdrant for retrieval, Redis for shared limits and conversation state.
7. **Continuous ingestion** with the data quality gate running in CI, so onboarding a new insurer's data room takes days, not weeks.
8. **Human-in-the-loop approvals**, the only place the assistant would ever be allowed to write.

---

## The one-line version

> Let code handle what must be exact (who you are, what you may see, which rule is in force, how much is paid), let retrieval find the evidence, and let the model do the one thing it's best at: explain it clearly.
