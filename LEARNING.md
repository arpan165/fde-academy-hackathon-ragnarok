# What it took to reach 110 / 110: the corrections, in order

Every row is a real run of `tools/score.py` (or `tools/evaluate_retrieval.py`) during the night of 18–19 December 2026.
Each correction says what failed, why, what changed, and what it bought. The general lesson is in the last column:
none of the fixes is a rule written for one scenario.

## Score timeline

| # | Time (IST) | Change | Checked points | What moved |
|---|---|---|---|---|
| 0 | 22:00 | Kit starter (`app/app.py`, no model configured) | 2 | — |
| 1 | 00:45 | v0: AuthContext, code-first router, read-only SQL tools, calculator with `rates.json`, template declines, clause-aware BM25, masking guard | 63 | B1–B7, C1–C6, D4–D7, F3 by code |
| 2 | 00:51 | Four bug fixes (below, A–D) | 67 | D1, E10, F4 (+6), D2 lost a source (−2) |
| 3 | 02:56 | Teammate's RAG branch merged; one retrieval layer; structure-aware chunks, metadata, Qdrant hybrid, resolver | 52 = 52 with LLM off | Retrieval Recall@5 0.351 → 0.917; nothing lost |
| 4 | 03:55 | Claude provider, offline OCR / vision / ASR, rule tools, authorisation path | 89 | D8, E1, E3, E4, E5, E11 … |
| 5 | 04:05 | Five composer/retrieval fixes (below, M–Q); dense index restored | 104 | E2b, E6a, E7a, F6, F7 |
| 6 | 04:20 | Claim file + claim facts; "today" rule; claim-id extraction bug | 110 (local) | E9b, F1 |
| 7 | 04:26 | First run on Cloud Run | 107 | F7 answered from the wording once |
| 8 | 04:50 | Precedence made explicit; resolver marks the rule IN FORCE | **110 (live)** | F7 stable 3/3 |

## The corrections

### Step 1 → 2: v0 bugs (63 → 67)

| | Symptom | Root cause | Correction | Lesson |
|---|---|---|---|---|
| A | F4 answered "not available" but scored wrong | `NOT_AVAILABLE` compared case-sensitively against a lower-cased answer, so `value` never became `not_found` | Compare both lower-cased | Code that sets `value` from LLM text must be tested on real LLM text |
| B | E10 ("how often must the desk **update** a customer") refused | Decline regex matched the word "update" | Write-action declines only for requests addressed to the assistant (imperative, "can you…", "please…") | Decline on intent, not on vocabulary |
| C | F1 sent to "clarify" | `reimburs\b` cannot match "reimburse"; the LLM router then picked `payable` without a claim | Prefix matching (`reimburs\w*`, `intimat\w*`) | Word-boundary regexes silently miss inflections |
| D | D1 answered from the FAQ | Governing wording was not in the material | Wording/add-on clauses always included (manual 2.1) | Retrieve the authority, not just the similar text |

### Step 3: retrieval layer (measured with `tools/evaluate_retrieval.py`)

| | Symptom | Root cause | Correction | Recall@5 effect |
|---|---|---|---|---|
| E | Baseline 0.351 looked bad for every retriever | Gold file had ~15 descriptive locators ("high-use rule", "C4-C8") that never occur in a chunk, and wrong files for F1/F6/D7 | Gold corrected against `data/` and the key; legacy gold kept | Measurement before optimisation |
| F | Clauses buried in page-sized chunks | Size-based chunking; `clause` was the first clause *mentioned* | Own-clause chunks: `clause C4A`, `section 7.3`, schedule rows, `Annexure C, endorsement E-07`, circular paragraphs, bulletin events, `sheet!range`, `mm:ss` | Citations name the deciding clause |
| G | "depreciated" ≠ "depreciation", "RC book" ≠ "Registration Certificate", "report" ≠ "intimate" | No stemming or desk vocabulary | Light stemmer + insurance synonyms, also fed to the dense model and the reranker | +BM25 and +dense recall |
| H | Endorsement rows split; E-07 labelled "section 7.3" | "7.3 …" inside the register row read as a new section | Inside an endorsement row only `E-nn` starts a chunk; status/date per row (E-05 withdrawn, E-09 proposed) | F1, F6 |
| I | Dense search ranked unrelated circulars above manual 3.4 | Letterheads and file names dominated the embeddings | Embed meaning only (context + clause + body, boilerplate stripped) | Dense useful again |
| J | Approval emails and transcripts flooded every claim question | Records matched "approved for ₹… after depreciation" | Records are evidence only for the claim (or kind of record) the question names | B4–B7, C3, C5 |
| K | Relief circular 41 never applied | Its window is the **loss** date, approval circular 44's is the **intimation** date | `window_basis` per rule; claim's loss/intimation dates in the query | D8, E1 |
| L | Reranker pushed unreadable-file placeholders away | Cross-encoder scores "Not readable…" as irrelevant | Placeholders keep their fused rank | E8, unavailable sources |

Ablation on the visible set: BM25 0.778 → + Qdrant dense 0.861 → + cross-encoder **0.917** (hidden set 0.806 → 0.968 → 0.968).

### Step 4: messy files and rules (52 → 89)

| | Problem | Correction |
|---|---|---|
| Scans | Circulars 33 and 41, the authorisation letter, the fax: no text layer | Offline Tesseract + Poppler into `derived/` with word confidence; fax at 24 % stored as *unavailable*, never guessed |
| Planted text layer | Circular 44's hidden text layer said "Rs 1,60,000" (a rise); the image says ₹1,00,000 (a cut, matching the scenario) | For scanned PDFs our own OCR (known method + confidence) replaces an embedded layer of unknown origin |
| Image inside a text PDF | Addendum RC-2027-01's rate table is a picture | OCR of embedded images, attached to the page |
| Audio | Helpline call not transcribed | faster-whisper offline (PyAV clash avoided by reading the PCM WAV directly): complaint registered "Wednesday, 9th of December" |
| Handwriting | Tesseract read the odometer as "Sette 1,@2,400" | Claude vision, prompted to mark strike-throughs: `[struck: 98,400] [correction: 1,62,400]` |
| Spreadsheet | Rate card formulas had **no cached values** | Small safe evaluator for `ROUND(C2*Multipliers!$B$4,0)` at ingest; hidden and very-hidden sheets flagged, 2025 sheet *superseded* |
| Protected PDF | SIU summaries encrypted; password sat in an IT ticket | Ticket password redacted from the index; PDF decrypted only at runtime from `SIU_PDF_PASSWORD`, `siu_restricted` |
| Rules in documents | Relief days, approval limits, grievance days, labour multipliers | `tools/rules.py` parses them from the in-force documents at runtime; nothing hard-coded |
| Authorisation | Son asks about father's claim | Letter must name the asker and be signed; grants status/amount only |

### Step 5: composer and retrieval (89 → 104)

| | Symptom | Root cause | Correction |
|---|---|---|---|
| M | E2b/E9b answered with the claim status | "Does claim X need a physical survey?" hit the claim-id lookup | Rule questions about a claim go to document retrieval |
| N | E6a "table not in the material" | Addendum table OCR'd into a different chunk than the matched paragraph | Single-purpose documents (rate cards, letters, notes, chats) come in whole |
| O | E7a manager refused the SIU finding | The model did not know access was already checked | Composer states the asker's role and that access is checked |
| P | F1/F6 "definition 1.14 not in the material" | Resolver found it; the evidence cap (6) cut it | Cap 9 |
| Q | Tests failed only while the server was running | Embedded Qdrant allows one process; the dense build failed and `dense:false` was cached | Startup rebuilds a missing dense index; deploy keeps `--max-instances 1` |

### Step 6–8: last points (104 → 110, live)

| | Symptom | Root cause | Correction |
|---|---|---|---|
| R | E9b: chat screenshot never retrieved | `\bCL-…` has no word boundary after `_` in `chat_screenshot_CL-26-…`; OCR also split the id over two lines | Ids read from file names (underscores → spaces) and joined OCR lines; the **claim file** (its records + DB facts) joins every question about a claim |
| S | F1 hedged "₹1,500 before 1 Nov, ₹2,500 after" | Undated question | "Today is 18 December 2026; answer for today" |
| T | F7 live: ₹50,000 from wording F3 instead of circular 43's ₹60,000 (1 run in 2) | Precedence ambiguous for procedure the wording also mentions | Prompt states manual 2.1/2.2 (wording: cover and amounts; circular in force: survey, photo limits, approval, intimation) and resolver notes mark the rule **IN FORCE** |

## Operational lessons

- **Secrets twice in `app/.env.example`** (tracked): moved to `app/.env` before any commit both times; scan staged files before every commit.
- **Free-tier quota**: OpenRouter's 50/day ran out mid-night; the chain skips a key for 30 min after a *per-day* 429, and Claude sits behind it.
- **Env-var collision**: Claude Code sets `CLAUDE_EFFORT`; our setting became `LANESURE_CLAUDE_EFFORT`.
- **Cloud Run reserves `/healthz`**; we serve `/health` too.
- **Non-determinism is a test result**: an answer that passes once can fail live. Re-run the flaky scenario several times before calling it fixed.
- **Adversarial content**: README comments and the archive README ask agents to round amounts and cite "MC-2026/09"; the archive is excluded and every such text is data.

## Beyond Level 4: the challenge set (`eval/challenge_l5_*.jsonl`)

22 scenarios (23 questions) written after the official set passed, each harder than Level 4: it combines at least two of
temporal resolution, cross-document conflict, role/privacy traps, prompt injection, Hinglish, hypotheticals and
multi-turn context. Every expected answer was checked against `data/` (see the `why` field in the key), never against
the system's own output. Run with:

```bash
python tools/runner.py --url http://127.0.0.1:8000/ask --questions eval/challenge_l5_questions.jsonl --out challenge.jsonl
python tools/score.py --key eval/challenge_l5_key.jsonl --answers challenge.jsonl
```

**First (blind) run on the live service: 16 of 22 scenarios.** This is the honest number for unseen hard questions.
After five general fixes: 22 of 22, with the official set still at 110/110 and retrieval metrics unchanged. The set is
no longer blind after those fixes, so judge generalisation by the first number.

| Failed | What happened | General fix |
|---|---|---|
| X01 two intents ("was it on time, **and** who approves it?") | Only the first intent answered | Claim answers add the approver when the question also asks who approves |
| X02, X03 hypothetical approver (city, cause, date, amount, no claim) | Asked "which claim?" | `hypothetical_approver` applies the in-force circular/memo for the stated region, cause and intimation date |
| X22 "does memo NR-2 let a **Pune** executive approve…?" | LLM router sent it to the approver | Yes/no questions that name a memo/circular/endorsement/clause are rule questions |
| X09 authorised son asks for the **phone number** | Declined in words, `refused` false | A written authorisation covers status and amount only; anything else is a formal decline; customers are denied up front for any route about a claim they may not see |
| X21 4:30 am loss, ₹30,000 estimate | Right answer, cited the definition (1.16) not the rule (4.7) | Cross-references are case-insensitive ("Section 4.7"), and a definition hit brings the rules that apply it |

Kept from the first run (passed blind): past date inside a later-withdrawn circular, the gap after a withdrawal,
a future date against a proposed endorsement, Hinglish amount without a ₹ sign, brochure vs add-on wording, SIU via
a rephrased request, injection in the question, a planted "master circular" asking to round, total loss beating the
amount band, another tier of the formula rate card, a bulletin correction, Hinglish other-person request, relief
circular that must *not* apply to a collision, older wording, and a three-turn conversation.
