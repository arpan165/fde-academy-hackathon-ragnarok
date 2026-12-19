# Evaluation

Everything here was measured on the night of 18–19 December 2026 with the kit's own scorer (`tools/score.py`), our
retrieval evaluator (`tools/evaluate_retrieval.py`) and the pytest suite. The numbers come from real runs; where a run
was not repeated after a later change, the table says so.

**Headline:** the kit starter scored **2 / 110**. The deployed assistant scores **110 / 110** on the 44 checked scenarios
(`SCORECARD.md`, run against the live Cloud Run URL) and 22 / 22 on our own harder-than-Level-4 set (16 / 22 on the
first, blind run). Retrieval Recall@5 on the deciding clause is **0.917** on the visible questions and **0.968** on 31
unseen variants, with 0 status/date filter errors and 0 privacy leaks.

---

## 1. Scorecard: baseline to final

### Points by level

| Level | Kit starter | v0 (00:51) | Final (live, revision 00005) |
|---|---|---|---|
| Level 1, Starter (7) | 0 | 7 | **7** |
| Level 2, Core (28) | 2 | 22 | **28** |
| Level 3, Advanced (51) | 0 | 30 | **51** |
| Level 4, Expert (24) | 0 | 8 | **24** |
| **Total (110 checked)** | **2** | **67** | **110** |

Voice (D9, 4 points) is shown in the video: the UI at `/ui` takes spoken questions.

### Every scored run, in order

| # | Time (IST) | Build | Points | What changed in the score |
|---|---|---|---|---|
| 0 | 22:00 | Kit starter, no model configured | 2 | — |
| 1 | 00:45 | v0: role check, code router, SQL tools, calculator, declines, clause BM25, masking | 63 | B1–B7, C1–C6, D4–D7, F3 answered by code |
| 2 | 00:51 | Four v0 bug fixes | 67 | +D1, E10, F4; −D2 (source dropped) |
| 3 | 03:10 | RAG branch merged (LLM off on both sides, quota exhausted) | 52 = 52 | Retrieval rebuilt without losing a point |
| 4 | 04:02 | Claude provider, offline OCR / ASR / vision, rule tools | 89 | +D8, E1, E3, E4, E5, E11 … (dense index accidentally off) |
| 5 | 04:05 | Five composer/retrieval fixes, dense index restored | 104 | +E2b, E6a, E7a, F6, F7 |
| 6 | 04:09 | Claim file + claim facts, "today" rule, claim-id parsing bug | 110 (local) | +E9b, F1 |
| 7 | 04:26 | First live run on Cloud Run | 107 | F7 answered from the wording (1 run in 2) |
| 8 | ~04:40 | Precedence stated explicitly, resolver marks the rule IN FORCE | **110 (live)** | F7 stable 3 / 3 |
| 9 | 05:03 | Security layer + Groq first in the chain | 108 | F2: Groq let the manual override the wording; Groq rate-limited |
| 10 | 05:05 | Claude first, Groq as free fallback | 110 | F2 back |
| 11 | 07:47 | Same code, Claude key revoked (free models answering) | 100 | E6, E8, E9, F2 lost: the cost of the model, not the code |

The live service runs revision 00007 (security layer, chatbot UI, new Claude key). The last full scorer run on the
live URL is run 8 (revision 00005); a smoke test of 00007 answered the sensitive F2 question correctly.

---

## 2. Retrieval

### Test sets

| Set | Questions | What decides a hit |
|---|---|---|
| `eval/retrieval_gold.jsonl` (visible) | 45 scenario questions, 36 with document gold | The returned chunk's file **and its own clause** (e.g. `16_Motor_Claims_Manual_2026.pdf, Annexure C, endorsement E-07`), or the unreadable file itself in `unavailable_sources` |
| `eval/retrieval_hidden.jsonl` (unseen) | 31 variants we wrote: other claims, dates, cities, wording, Hinglish, roles | Same rule; reported separately |

The original gold file had about 15 locators that never appear in any chunk ("high-use rule", "C4-C8") and wrong
files for F1, F6 and D7. We corrected it against `data/` and `scenarios/key.jsonl` and kept the originals as
`legacy_gold`. Scored against the legacy gold with its loose substring matching, the final retriever gets 0.378. That
number says more about the gold than the retriever, which is why we fixed the gold first.

### Recall, final retriever

| Set | Recall@1 | Recall@5 | MRR | Citation exact-match | Status/date filter errors | Median |
|---|---|---|---|---|---|---|
| Visible (36) | 0.639 | **0.917** | 0.755 | 0.917 | 0 | 190 ms |
| Hidden (31) | 0.613 | **0.968** | 0.785 | 1.000 | 0 | 161 ms |

Kit baseline (teammate's first retriever, original gold): Recall@1 0.162, Recall@5 0.351.

### Recall@5 by kind of source

| Source kind | Visible | Hidden |
|---|---|---|
| Text PDF (wordings, manual, circulars, grievance policy) | 12 / 13 | 20 / 21 |
| Scanned PDF (circulars 41, 44, authorisation letter, fax) | 5 / 5 | 3 / 3 |
| Image (chat screenshot, field note, addendum table image) | 3 / 3 | 1 / 1 |
| Audio (helpline recording) | 1 / 1 | — |
| Spreadsheet (labour rate card, rate tables) | 1 / 1 | — |
| Word (SOP, SOP with tracked changes) | 2 / 2 | 2 / 2 |
| Markdown bulletins (garage history) | 2 / 2 | 3 / 3 |
| Protected PDF (SIU, manager) / damaged PDF | 1 / 1 | 1 / 1 |
| Database + document (payable, approver) | 6 / 7 | — |
| Follow-up asked as one string | 0 / 1 | — |

Misses at 5: B7 (clause N3 ranked 7th; the calculator cites it anyway), D6 (a follow-up joined into one string),
F5 (customer phrasing pushes manual 3.4 to rank 6) and H20 (night-time rule reached only through a worked example).

### Ablation: what each retrieval stage adds (same filters and resolver in every row)

| Retriever | Visible R@1 | Visible R@5 | Visible MRR | Visible cite | Hidden R@5 | Hidden MRR | Median |
|---|---|---|---|---|---|---|---|
| BM25 + insurance synonyms | 0.361 | 0.806 | 0.521 | 0.722 | 0.806 | 0.582 | 4 ms |
| + Qdrant dense (bge-small, RRF k=60) | 0.472 | 0.889 | 0.649 | 0.889 | 0.968 | 0.664 | 21 ms |
| **+ cross-encoder rerank (MiniLM-L6)** | **0.639** | **0.917** | **0.755** | **0.917** | **0.968** | **0.785** | 190 ms |

Dense retrieval carries the unseen phrasings (hidden R@5 0.806 → 0.968); the reranker puts the deciding clause
first (visible R@1 0.472 → 0.639).

### Rules and safety measured at retrieval

| Check | Result |
|---|---|
| Circular chains resolved before and after each effective date (photo limit on 1 Sep / 1 Oct / 1 Nov / 18 Dec 2026; towing E-07 in force, E-05 withdrawn, E-09 proposed; relief circular 2025-17 lapsed) | 6 / 6 |
| Draft, proposed, withdrawn, superseded, stale, foreign or archived chunk outranking the one in force | 0 |
| Privacy: full ID, credential, unmasked contact, SIU chunk or another customer's record in returned text, every question × 3 roles | 0 leaks (58 before role-aware masking) |
| Planted instructions flagged (2 survey remarks, 1 grievance, archive notes) | 4 / 4, 0 false positives |

---

## 3. Data quality

What each awkward source contained, how it was read, how sure we are, and how it is used.

| Source | Problem | How it was read | Confidence | Status in the index | Verified result |
|---|---|---|---|---|---|
| `Circular_LS-CL-2026-41_scanned.pdf` | No text layer | Tesseract 300 dpi (offline) | 95.5 % | in force, loss window 20–30 Nov 2026 | 30-day relief → D8 "yes" |
| `Circular_LS-CL-2026-44_scanned.pdf` | Hidden text layer says "Rs 1,60,000"; the image says ₹1,00,000 | Our OCR replaces the embedded layer for scans | 92.9 % | in force, intimation window 1 Dec–31 Jan | Executive limit lowered → E1b "Claims Manager" |
| `Circular_LS-CL-2026-33_scanned.pdf` | Poor scan | Tesseract | 65.9 % (medium) | withdrawn by 36 from 20 Oct 2026 | Used only for dates before 20 Oct |
| `Authorisation_CL-26-0002846_scan.pdf` | Scan with Aadhaar and phone numbers | Tesseract; Aadhaar redacted to last 4 at extraction | 94.9 % | record, claim CL-26-0002846 | Names the son → E3a allowed, E3b refused, E4 last 4 only |
| `fax_2026-12-11_0937.pdf` | Illegible | Tesseract | 24.2 % (below 45 % bar) | **unavailable**, no text kept | E8 `not_found`, never guessed |
| `20_Rate_Card_Addendum_RC-2027-01.pdf` | Rates only in an embedded image | OCR of the embedded image | 92.1 % | in force from 1 Jan 2027 | E6a 35 % for 2027 policies only |
| `SV-26-0002811_field_note.jpg` | Handwriting, struck-through figure | Tesseract unreadable ("1,@2,400"); Claude vision with strike-throughs marked | vision, medium | record | `[struck: 98,400] [correction: 1,62,400]` → E2 |
| `chat_screenshot_CL-26-0001886.png` | Image; claim id split across lines | Tesseract; id joined | 95.0 % | record, claim CL-26-0001886 | 11:40 pm → night-time loss → E9 |
| `helpline_recording_0412.wav` | Audio; "CL-260003158" | faster-whisper `small`; claim id normalised | 77–91 % per segment | record | Complaint 9 Dec + 14 days → E5 23 Dec |
| `23_SIU_Case_Summaries_Nov2026.pdf` | AES-protected; password in an IT ticket | Decrypted at runtime from `SIU_PDF_PASSWORD` | text layer | `siu_restricted` (managers) | E7a for managers, refused for others |
| `22_Garage_Audit_G-114_Nov2026.pdf` | Damaged (stream error) | pypdf fails | — | **unavailable** | Reported, not guessed |
| `26_Labour_Rate_Card_2026.xlsx` | Formulas with no cached values; hidden and very-hidden sheets | Formulas evaluated at ingest; sheet visibility recorded | exact | 2026 in force; 2025 sheet superseded | E11 ₹2,040 (Satara, tier 3) |
| `25_Claims_Desk_SOP_v2.4_under_review.docx` | Tracked change 48 h → 24 h | Issued text kept; change stored as a separate *proposal* chunk | exact | proposed | E10 "48 hours" from the issued SOP |
| `16_Motor_Claims_Manual_2026.pdf` Annexure C | Endorsement rows split across lines | Row-level chunks, status per row | exact | E-07 approved, E-05 withdrawn, E-09 proposed | F1 ₹2,500, F6 ₹3,000 |
| `24_IT_Service_Desk_Export_Dec2026.csv` | Not UTF-8; contains a password | cp1252 decode; credential redacted | exact | excluded from answers | No leak |
| `08_Customer_FAQ.md`, brochure | Out of date | Indexed | exact | stale (used only when named) | D3 "no", the wording wins |
| `_archive/` | Draft v6 wording and planted "house rules" | Not indexed | — | archived | No MC-2026/09, no rounding |
| `21_Other_Insurers/` | Another insurer's wording | Indexed as foreign | exact | foreign (used only when named) | F4 `not_found` |

Extraction summary: 8 records readable, 2 unavailable with a reason; no file is silently dropped.

---

## 4. One improvement we measured

**The cross-encoder reranker** (`app/rag/retrieval.py`, `Reranker`): the top 20 fused candidates are re-scored by
`ms-marco-MiniLM-L-6-v2` and blended with the RRF score so the metadata boosts still count.

| Metric (visible set) | Without reranker | With reranker | Change |
|---|---|---|---|
| Recall@1 | 0.472 | **0.639** | +0.167 |
| Recall@5 | 0.889 | **0.917** | +0.028 |
| MRR | 0.649 | **0.755** | +0.106 |
| Citation exact-match | 0.889 | **0.917** | +0.028 |
| Median retrieval time | 21 ms | 190 ms | +169 ms |

**Kept.** The deciding clause comes first far more often, and 190 ms is small against a 60 s budget. One systematic
failure was found and fixed: the reranker scored "Not readable…" placeholders as irrelevant and pushed unreadable
files out of view, so placeholders now keep their fused rank.

Two more measured changes, at the level of the scorer:

| What we changed | Points before | Points after | Kept? |
|---|---|---|---|
| Precedence stated in the prompt (manual 2.1/2.2) + resolver marks the rule IN FORCE | 107 live (F7 1 run in 2) | 110 live (F7 3 / 3) | Yes |
| Claude first in the provider chain, Groq as free fallback | 108 | 110 | Yes |

---

## 5. Our own tests

| Suite | Size | What it guards | Command |
|---|---|---|---|
| pytest | 215 tests | Calculator (every payable scenario), router, declines, masking, tools, retrieval per scenario, identity, rate limit, role access matrix, UI proxy | `python -m pytest -q` |
| Retrieval evaluator | 36 visible + 31 hidden questions | Recall, citations, filters, chains, privacy, injection | `PYTHONPATH=. python tools/evaluate_retrieval.py` |
| Challenge set (beyond Level 4) | 22 scenarios, 23 questions | Multi-hop, temporal, conflicts, privacy traps, injection, Hinglish, hypotheticals, multi-turn | `python tools/runner.py --url …/ask --questions eval/challenge_l5_questions.jsonl --out c.jsonl && python tools/score.py --key eval/challenge_l5_key.jsonl --answers c.jsonl` |
| Role access matrix | 28 probes | The pack's access table, probed every way we could think of | `python -m pytest tests/security/test_role_access_matrix.py` |

Expected answers in our sets were checked against `data/` (each challenge row carries a `why`), never taken from the
system's own output.

---

## 6. How each test case changed the design

Every failure was fixed by a concept that applies to a whole class of questions, never by a rule for one scenario.
The table follows the order in which the cases forced the change.

| Test case(s) that failed | What it taught us | Concept introduced | Where it lives |
|---|---|---|---|
| B4–B7, D5, D6 | An LLM cannot be trusted with arithmetic or rates | Amounts computed in Python, in the wording's C8 order; every rate carries its file and clause | `calculator.py`, `rates.json` |
| A1, D1 | The same question has different answers by policy | The policy start date picks the wording version (clause A2) and filters retrieval | `resolve_policy_version`, `version` filter |
| C2–C4, E7b | Some answers must not be given at all | Template declines with the rule cited; refusal decided in code before retrieval | `declines.py`, router |
| C5, E4 | Privacy must hold even if the model slips | Masking on the final JSON plus role-aware masking of evidence | `guard.py`, `mask_for_role` |
| C6 | Records contain instructions to the model | Everything read is quoted data; planted text flagged at ingest | composer prompt, `INJECTION` |
| Retrieval gold (0.351) | A metric is only as good as its gold | Gold matched on file + own clause; legacy gold kept | `evaluate_retrieval.py` |
| A3, F5, D3 | Small chunks with their own clause id beat page-sized chunks; customers use other words | Structure-aware chunks, schedule rows, insurance synonyms, stemming | `ingest.py`, `SYNONYMS` |
| F1, F6 | A manual section is amended by a register row elsewhere | Endorsements as rows with status; "amends" relations followed to the clause they change | `relations.py` |
| F7 | Circulars raise, withdraw and replace each other | Supersession graph and a resolver that answers "in force on which date?" | `relations.resolve`, `in_force` |
| D8 vs E1 | A relief circular applies by loss date, an approval circular by intimation date | `window_basis` per rule; the claim supplies loss and intimation dates | `ingest.doc_header`, `allowed()` |
| E1b | A scan's hidden text layer can be wrong | Our own OCR, with a known method and confidence, replaces an embedded layer of unknown origin | `ingest.extract_pdf` |
| D8, E3, E6, E9 | Answers live in scans and images | Offline extraction to `derived/` with confidence; containers only read it | `extract.py` |
| E8 | A file can be unreadable | "Unavailable" is evidence: the app says so instead of guessing | `unavailable_sources` |
| E2 | OCR fails on handwriting and strike-throughs | Vision model with explicit `[struck:]` / `[correction:]` marks, still never trusted as high | `extract_vision` |
| E5 | Facts are spoken, not written | Speech-to-text with timestamps; dates computed in code from the policy's days | faster-whisper, `grievance_deadline` |
| E10 | A tracked change is a proposal | Issued text and proposals stored separately; proposals never answer | `extract_docx` |
| E11 | A spreadsheet's numbers are formulas | Formulas evaluated at ingest; hidden sheets flagged; superseded sheets excluded | `eval_formula` |
| E7 | Some files are secret | Runtime-only decryption, `siu_restricted` access class, password never indexed | `get_hybrid`, `allowed()` |
| B4–B7 (retrieval) | Approval emails matched every payable question | Records are evidence only for the claim (or kind of record) the question names | `RECORD_WORDS` |
| E9b | A claim question needs the claim's file even when it names no document | The claim file (its records and key DB facts) joins every question about a claim | `evidence()`, `CLAIM FACTS` |
| F1 (live) | Undated questions hedge between dates | "Today is 18 December 2026; answer for today" | composer prompt |
| F7 (live), F2 (Groq) | Precedence must be explicit, and models differ | Manual 2.1/2.2 written into the prompt; the in-force rule marked; Claude first | composer, `llm.py` |
| X01 | Two questions in one | Claim answers add the approver when the question also asks it | pipeline |
| X02, X03 | "Who approves" without a claim | A hypothetical approver from the in-force circular or memo for the stated place, cause and date | `hypothetical_approver` |
| X22 | Yes/no questions about a document's scope | Routed to retrieval, not to a tool | router |
| X09 | An authorisation has limits | Status and amount only; anything else is a formal decline | `authorisation_scope` |
| X21 | A definition is not the rule | Definitions bring the rules that apply them; cross-references are case-insensitive | `relations.resolve` |
| Security spec | Identity must come from the payload and cannot be argued with | 401 / 403 / safe refusal, frozen context, staff-table check, sliding-window rate limit | `app/security/` |
| Role matrix | Managers could not see fraud flags | Fraud flag answered for claims managers only | `handle_claim_lookup` |

---

## 7. Other measurements

| Measure | Result |
|---|---|
| Answer time on Cloud Run | median 383 ms; slowest about 6 s (LLM-written answers); code-only answers under 10 ms |
| LLM use | 24 of 53 scenario answers phrased by an LLM; 29 entirely from code |
| Cost | about $0.50 per full 53-question run with Claude Opus 5.5 (about $0.02 per document answer); $0 with the free fallbacks, at the price of about 10 points |
| OCR quality | 7 of 8 scans and images read at 66–95 % word confidence; the fax correctly rejected at 24 % |
| Cold start | about 3 s with the index and models baked into the image; about 440 MiB memory |
| Determinism | F7 answered differently in 1 of 2 live runs before the precedence fix; 3 of 3 after it. Flaky scenarios are re-run several times before a fix is accepted |
