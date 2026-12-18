# Evaluation

## Scorecard

### Branch `feat/rag-pipeline`, 2026-12-19 04:20 IST (local `http://127.0.0.1:8002/ask`)

**110 of 110 checked points** (44 of 44 scenarios), plus voice D9 (4) in the video. Full table in [SCORECARD.md](SCORECARD.md).

| Level | v0 (main, 00:51) | This branch |
|---|---|---|
| Level 1 | 7 of 7 | 7 of 7 |
| Level 2 | 22 of 28 | 28 of 28 |
| Level 3 | 30 of 51 | 51 of 51 |
| Level 4 | 8 of 24 | 24 of 24 |
| **Total** | **67** | **110** |

24 of 53 answers were phrased by Claude Opus 5.5 (the free OpenRouter models were over their daily cap and were
skipped); 29 came from code (calculator, SQL tools, rules read from circulars, declines). Median answer 6 ms, slowest
6.0 s. With the LLM switched off (template answers) main and this branch both score 52, so the retrieval changes
lose nothing when no model is available.

What moved the score: offline OCR / vision / audio into `derived/` (D8, E1, E2, E3, E4, E5, E6, E9), the supersession
resolver and endorsement linking (F1, F6, F7), records attached to their claim (E8, E9b), runtime SIU decryption for
managers (E7a), formula evaluation for the hidden-sheet rate card (E11), and rule tools that read limits from the
in-force circulars instead of hard-coding them (intimation relief, approval limits, complaint deadline, labour rate).


### Earlier: v0 run, 2026-12-19 00:51 IST (commit e157f95, local `http://127.0.0.1:8000/ask`)

**67 of 110 checked points** (30 of 44 scenarios), plus voice D9 (4) in the video. Full table in [SCORECARD.md](SCORECARD.md).

| Level | Points |
|---|---|
| Level 1, Starter | 7 of 7 |
| Level 2, Core | 22 of 28 |
| Level 3, Advanced | 30 of 51 |
| Level 4, Expert | 8 of 24 |

LLM: OpenRouter `nvidia/nemotron-3.5-lightning:free` wrote 18 of 53 answers (document questions and the surveyor-remarks
summary); the other 35 came from code (calculator, SQL tools, declines, garage history). Median answer time 1.4 s with
the LLM (max 2.2 s), ~1 ms without.

Previous run the same night: 63 of 110. The four fixes are in commit e157f95 (see "One improvement you measured").


### Beyond Level 4: challenge set (22 scenarios, `eval/challenge_l5_*.jsonl`)

| Run | Scenarios handled |
|---|---|
| First run, blind, live Cloud Run (commit d263830) | **16 of 22** |
| After five general fixes (LEARNING.md), local | 22 of 22; official set still 110 / 110 |

The blind number is the one that predicts unseen questions; the fixes are general (multi-intent claim answers,
hypothetical approver, document yes/no routing, authorisation scope, definition → rule links), not per question.

### Still failing, and why

| Scenario | Why it fails in v0 | Planned fix |
|---|---|---|
| D8, E1b | Answer depends on scanned circulars LS-CL-2026-41/-44; scans are not OCR'd and circulars do not yet vary rules in code | OCR + circular-aware rules (approval limits, intimation relief) |
| E2a, E9a | Handwritten field note (JPG) and chat screenshot (PNG) not ingested | Vision model / OCR, cached by file hash |
| E3a, E4 | Authorisation letter is a scan; without it the son is declined, and ID digits are unreadable | OCR + authorisation check (manual 9.5/9.6) |
| E5 | Helpline recording (WAV) not transcribed | Whisper transcription + grievance clause R2 date maths in code |
| E6a | Rate only in an image inside the RC-2027-01 addendum | OCR the table image |
| E7a | SIU PDF is password-protected | Decrypt for managers only |
| E11 | Labour rate card is a spreadsheet with formulas/hidden sheets; spreadsheets not ingested | Read xlsx with formulas evaluated |
| F1 | Needs 7.3 -> Annexure C endorsement E-07 (₹2,500); model named the section but not the amount | Cross-reference following: attach in-force endorsements to the section they amend |
| F2 | Manual 6.4 (₹50,000 cap) outranked the add-on wording, which sets no cap | Precedence-aware retrieval (manual 2.1: wording prevails) |
| A4 | Model stretched the ≤1,500 cc deductible rule to an electric car | Stronger groundedness check, or a larger model |
| D2 | Right answer (50%), but the Hinglish query did not surface add-on clause N2 as a source | Always add the add-on wording when an add-on is named |

## Retrieval

Measured separately from final answers with `PYTHONPATH=. python tools/evaluate_retrieval.py` (add `--legacy` to also
score the original gold file). Questions go through the same path as `/ask` (router entities, wording version from
policy/claim, relevant dates) into `retrieve()`. A hit means the **file and the chunk's own clause** match the gold
(`16_Motor_Claims_Manual_2026.pdf, Annexure C, endorsement E-07`), not a substring anywhere in the text.

- `eval/retrieval_gold.jsonl`: the visible scenarios, 36 with document gold. Gold was corrected against `data/` and
  `scenarios/key.jsonl` (the original entries are kept as `legacy_gold`: ~15 were descriptions that never occur in a
  chunk, e.g. "high-use rule", and some pointed at the wrong file).
- `eval/retrieval_hidden.jsonl`: 31 variants written for this evaluation (different claims, dates, cities, wording,
  Hinglish, roles), reported separately.

### Before and after (run 2026-12-19 ~03:45 IST, branch `feat/rag-pipeline`)

| Retriever | Set | Recall@1 | Recall@5 | MRR | Citation exact | Filter errors | Median |
|---|---|---|---|---|---|---|---|
| Teammate `app/rag` v1 (size chunks, BM25), original gold + loose match | visible (37) | 0.162 | 0.351 | — | — | not measured | — |
| BM25 only (new chunks, metadata filters, resolver) | visible | 0.306 | 0.778 | 0.475 | 0.722 | 0 | 3 ms |
| + Qdrant dense (bge-small, RRF k=60) | visible | 0.417 | 0.861 | 0.612 | 0.889 | 0 | 20 ms |
| **+ cross-encoder rerank (MiniLM-L6)** | **visible** | **0.639** | **0.917** | **0.755** | **0.917** | **0** | 213 ms |
| BM25 only | hidden (31) | 0.419 | 0.806 | 0.584 | 0.903 | 0 | 2 ms |
| + Qdrant dense | hidden | 0.452 | 0.968 | 0.659 | 0.968 | 0 | 25 ms |
| **+ cross-encoder rerank** | **hidden** | **0.548** | **0.968** | **0.747** | **1.0** | **0** | 178 ms |

Other measurements (same run):

| Check | Result |
|---|---|
| Circular-chain accuracy (photo limit on 1 Sep / 1 Oct / 1 Nov / 18 Dec 2026; towing E-07 vs E-05/E-09; lapsed 2025-17) | 6 / 6 |
| Extraction (derived/) | 7 readable (OCR 66–95 % word confidence), 3 unavailable with reason: fax (OCR 24 %, never guessed), damaged audit PDF, audio (transcriber not installed) |
| Privacy leakage over returned chunk text, every question × customer / executive / manager | 0 (was 58 contact leaks before role-aware masking) |
| Injection-flag coverage on the planted instructions (2 survey remarks, 1 grievance, archive notes) | 4 / 4, 0 false positives on clean rules |
| Recall@5 by source type (visible) | text PDF 5/6, Word 1/1, tracked changes 1/1, spreadsheet 1/1, scan 3/3, image 3/3, audio 1/1 (as unavailable), protected PDF 1/1 (manager, runtime decryption), unreadable scan 1/1 |

Remaining misses: B7 (third Nil-Dep claim: clause N3 is ranked 7th; the calculator cites it anyway), D6 (follow-up asked as
one joined string), F5 (customer phrasing "for my claim" pushes manual 3.4 to rank 6), H20 (night-time loss: 4.7 found
only via a worked situation).

### Measured change: reranker

The cross-encoder costs ~190 ms a question and raises visible Recall@1 from 0.417 to 0.639 and MRR from 0.612 to 0.755.
Kept. One systematic failure was fixed: "unreadable" placeholders were scored irrelevant, so they now keep their fused
rank.

## Your own tests

- `tests/test_rag_scenarios.py`: 35 retrieval assertions for A1–A4, C4–C6, D1, D3, D4, D7, D8, E1–E11, F1–F8 (sources
  returned, statuses/dates excluded, role rules), never on LLM wording.
- `eval/retrieval_hidden.jsonl`: 31 hidden-variant questions. Run everything with `python -m pytest -q` and
  `PYTHONPATH=. python tools/evaluate_retrieval.py`.

## One improvement you measured

| What you changed | Points before | Points after | Kept? |
|---|---|---|---|
| Case-insensitive "not available" detection; write-action declines only for requests addressed to the assistant; prefix keyword matching for routing; governing wording chunks always lead the LLM material (commit e157f95). D1, E10 and F4 now pass (+6); D2 regressed (-2): its answer is still right but the add-on clause dropped out of the cited sources | 63 | 67 | Yes, D2 fix planned |

## Anything else you measured (optional)

[Answer time, cost per answer, OCR accuracy, or a RAGAS, DeepEval or promptfoo run.]
