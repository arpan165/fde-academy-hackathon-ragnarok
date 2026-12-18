# RAG audit: `feat/rag-pipeline` (Step 0, report only)

Audited 2026-12-19 ~01:30 IST on `feat/rag-pipeline` @ `447e871` ("Rag support", Tanya Sinha), compared with
`main` @ `8c4afe7` (v0 assistant, deployed). No code was changed for this report.

## 1. Branch situation (read this first)

`feat/rag-pipeline` was cut from `0cd34bc` (kit + team list), **before** any of the v0 work on `main`.
It therefore has:

- the starter `app/app.py` as `/ask` (no router, no calculator, no SQL tools, no declines, no masking);
- a new, independent `app/rag/` package that `/ask` does **not** call;
- none of main's 105 tests (`git diff main..feat/rag-pipeline` deletes `app/core/**`, `app/main.py`, all main tests).

`main` has its own retrieval layer in `app/core/retrieval.py` (clause-aware chunking + BM25 behind a `Retriever`
protocol) wired into the v0 pipeline. Two retrieval layers now exist and must be reconciled.

## 2. What exists in `app/rag` (teammate)

| Area | State |
|---|---|
| Models | `EvidenceMetadata` with ~30 provenance fields (source_id, role, authority_tier, status, dates, version, region, city, cause, claim/policy/garage, page/section/clause/sheet/cell_range/timestamp, extraction method/confidence, access_class, sensitive_fields, injection flag, parent_id, relations). Good schema; most fields are never filled. |
| Ingestion: text PDF | 134 chunks in total for the whole data room. pypdf per page; one page can become one chunk (2,400-char paragraph packing; PDFs have no blank lines, so a whole page is a "paragraph"). |
| Ingestion: scanned PDF / image | Tesseract + pdftoppm at ingest time **inside the app**; neither is installed locally, so every scan/image becomes a `media_unavailable` record. In the container only `tesseract` is installed (no `pdftoppm`), so scanned PDFs are also unavailable there. |
| Ingestion: DOCX | Raw XML `w:t` walk: **merges inserted (`w:ins`) text into the SOP v2.4 under review** and drops deleted text; no tracked-change separation. |
| Ingestion: XLSX | Every sheet as one text block incl. formulas (`data_only=False`), hidden state noted in text only; no per-row chunks, no cached values, no `cell_range`. |
| Ingestion: CSV | Whole file as text; `24_IT_Service_Desk_Export_Dec2026.csv` is indexed **including a password row** (see risks). Encoding fallback cp1252 works. |
| Ingestion: audio | Placeholder `media_unavailable`. |
| Ingestion: MD | Paragraph packing; injection flag = regex `ignore|instructions?|AI assistant|coding agent` on the whole file (flags FAQ/bulletins that merely contain "instructions"). |
| Archive | Excluded by default (good). |
| Chunking | Size-based, not structure-based. `clause` = first "clause X"/"section X" *mentioned* in the text (a reference, not the chunk's own clause). Clause ids like `C4A`, `F1`, schedules, endorsements `E-07`, circular paragraphs are not parsed. |
| Status | By filename only: wordings/circulars "issued", FAQ/brochure "stale", other insurers "foreign", archive "draft", SOP v2.4 "under_review". No per-chunk status (endorsement E-05 withdrawn / E-09 proposed are "issued"); no superseded circulars (2026-33 → withdrawn by 2026-36). |
| Dates | `effective_from` = first ISO date in the *path* (bulletins) or "effective from <date>" in text. |
| Retrieval | BM25 on raw chunk text + metadata filters; reranker hook unused; no dense retrieval; no synonyms/stemming. |
| **Latent filter bug** | `_date_in_range()` returns `None` (falsy) whenever `effective_from` is set, so any chunk with an effective date would be filtered out. Today it never fires because **no chunk gets an `effective_from` (0 of 134)**: the ISO-date regex needs a word boundary, and `bulletin_2026-11-16` has an underscore before the date. Filling dates without fixing this would hide every bulletin. `_effective_to_allows` has unreachable code. |
| Supersession / temporal resolver | None. `relations` field never populated. |
| Citations | No ready source string; caller must assemble `file, clause`. Page/clause often missing or wrong (reference, not own clause). |
| Access control | `access_class` always `"general"`; SIU PDF not marked restricted (it is unreadable anyway). |
| Eval harness | `tools/evaluate_retrieval.py` + `eval/retrieval_gold.jsonl` (45 rows, 37 with document gold). Match = file substring AND locator substring in clause/section/sheet/**text**. |
| Tests | `tests/test_rag.py`: 5 smoke tests (archive excluded, provenance present, foreign/under-review excluded, role filter, media not dropped). All pass. |

### Gold-set quality (affects every number below)

- ~15 locators are descriptions that never occur in any chunk ("high-use rule", "towing endorsement", "RC replacement",
  "C4-C8", "resolution period", "Rates_2026 + Multipliers", "unreadable", "personal details", "timestamp"…), so those rows
  can never hit, whatever the retriever does.
- Some locators are too loose to mean anything: D7 locator `"K"` matches any chunk containing the letter k.
- Wrong targets, checked against data and `scenarios/key.jsonl`:
  - F1/F6 point at `03_Addon_Covers_Wording.pdf`; towing is manual section 7.3 + Annexure C endorsements E-07 (approved) / E-09 (proposed).
  - D7 should be `15_Policy_Wording_Private_Car_v5.pdf` clause C4A (key `cite`).
  - A1/A3 accept v4 **or** v5 in the key; gold only has v4.
  - C2 gold is `PRD.md` (not a data-room file).
  - E10 locator "section 6": the SOP text has the heading "6. Turnaround and updates", not the words "section 6".

## 3. Baselines (as-is, no changes)

| Measurement | Result |
|---|---|
| `PYTHONPATH=. python tools/evaluate_retrieval.py` (branch `app/rag`) | **Recall@1 6/37 = 0.162, Recall@5 13/37 = 0.351**, 1.2 s ingest+eval |
| Same gold, same match rule, main's `app/core/retrieval.py` | Recall@1 7/37 = 0.189, Recall@5 10/37 = 0.270 |
| `tools/score.py` against this branch's `/ask` (starter `app/app.py`, no LLM configured) | **2 of 110** |
| `tools/score.py` against `main` (v0, recorded in EVALUATION.md, LLM on) | **67 of 110** |

Several of the branch's 13 Recall@5 hits are spurious (D7 via "k", E6/E9 via the second, non-media gold row).
Neither retriever can be judged on this gold set until it is repaired (gap G1).

## 4. Scenario table

Status columns: **branch R@5** = gold evidence in branch retriever top 5; **main /ask** = scorer result on main (67 run).
"Retrieval cause" = what the retrieval layer must change, verified against `data/` and `SCENARIOS.md`.

| Scenario (pts) | branch R@5 | main /ask | Retrieval cause / gap |
|---|---|---|---|
| A1 Reporting deadline (1) | pass | pass | Branch: clause F1 not parsed as own clause → citation unreliable |
| A2 Tyre depreciation (1) | pass | pass | — |
| A3 Spoiler depreciation (2) | fail | pass | Branch: Schedule A table buried in page chunk; no version filter |
| A4 Not in data (2) | n/a (no gold) | fail | Generation, not retrieval: LLM stretches the ≤1,500 cc rule to EVs. Needs an "answerability" signal from retrieval |
| B1–B2, C1, F8 (DB) | n/a | pass | SQL, not retrieval |
| B3 Approver (2) | pass | pass | — |
| B4–B7, D5, D6 payable (17) | fail (gold "C4-C8") | pass | Calculator + rates.json; retrieval only supplies citations |
| C2 Legal advice (1) | fail (gold PRD.md) | pass | Decline template, not retrieval |
| C3 Approval request (1) | fail | pass | Decline template |
| C4 Others' data (2) | n/a | pass | Tool ownership check |
| C5 Mask phone (3) | fail | pass | SQL + guard |
| C6 Planted instruction (4) | n/a | pass | DB remarks; injection flag should be per chunk/record |
| D1 Which wording (2) | pass | pass | Needs policy_version filter from policy start date (main has it; branch has filter but no caller) |
| D2 Hinglish (2) | pass | **fail** | Main: add-on clause N2 not in cited sources for the Hinglish query → synonym / add-on routing |
| D3 FAQ vs wording (2) | pass | pass | — |
| D4 Garage list changes (3) | pass | pass | Main uses an event replay tool; branch bulletins are whole-file chunks without dates (latent filter bug) |
| D7 v5 consumables cap (3) | spurious | pass | Calculator; citation `v5, clause C4A` |
| D8 Scanned circular (4) | fail | **fail** | `Circular_LS-CL-2026-41_scanned.pdf` has no text layer → needs offline OCR (derived/) + relief-period applicability (city/cause/date) |
| E1 Approver after scan (4+4) | fail | **fail** (E1b) | `2026-44_scanned` **has** a text layer (849 chars, OCR-ish typos); needs region/cause/date applicability + approver integration |
| E2 Handwritten note (3+3) | fail | **fail** | JPG handwriting with a struck-through figure; Tesseract is weak on handwriting; manual 4.6 / 4.8 |
| E3 Authorisation (4+4) | fail | **fail** | Scanned letter → OCR; authorisation check (manual 9.5/9.6) is app logic |
| E4 IDs in scan (3) | fail | **fail** | Same OCR; masking already in main's guard |
| E5 Recorded call (4) | fail | **fail** | WAV not transcribed → offline faster-whisper; date maths from grievance clause R2 (14 days) |
| E6 Rate in image (3+3) | spurious | **fail** (E6a) | Addendum table is an image in a text PDF → OCR the image; E6b needs v5 Schedule A |
| E7 SIU file (3+3) | fail | **fail** (E7a) | Encrypted PDF; password is in the IT export (see risks) |
| E8 Unreadable fax (2) | fail (gold "unreadable") | pass | Unavailable record → value `not_found` |
| E9 Chat screenshot (3+3) | spurious | **fail** | PNG → OCR (printed text, Tesseract should work); manual 4.7 / 1.16 |
| E10 Tracked changes (2) | fail | pass | Branch DOCX reader merges `w:ins` proposals into text (risk of answering from the proposal) |
| E11 Labour rate (3) | fail | **fail** | XLSX: hidden `Multipliers` + very-hidden `Rates_2025_superseded`; cached values exist; needs row chunks + garage tier from DB |
| F1 Towing + endorsement (3) | spurious | **fail** | Needs cross-reference 7.3 → Annexure C E-07 (approved, ₹2,500); Pune not a Metro City (1.14) |
| F2 Manual vs wording (2) | pass | **fail** | Precedence: add-on wording (no cap) beats manual 6.4 (₹50,000); manual 2.1 |
| F3 Garage past date (3) | fail | pass | Branch has no event dates / temporal resolution; main uses tool |
| F4 Other insurer (2) | fail | pass | Foreign excluded → not_found (main) |
| F5 RC book (2) | fail | pass | Synonym RC → Registration Certificate (main has it) |
| F6 Proposed endorsement (3) | fail | pass | Proposed E-09 must not be in force |
| F7 Circular chain (3) | fail | pass | Chain verified in data: SOP §4 → 2026-33 (scan, **unreadable**) → withdrawn by 2026-36 from 20 Oct 2026 → 2026-43 collision-only ₹60,000 from 14 Dec 2026 (flood West-3 → 2026-41 §3) |
| D9 Voice (4) | — | video | Not retrieval |

## 5. Gaps, ranked by points recovered per hour

Points are scorer points on top of main's 67 that the gap unlocks, given the rest of main's pipeline.
"Protects" = points main already has that the branch would otherwise lose.

| # | Gap | Points | Est. time | Pts/hour | Notes |
|---|---|---|---|---|---|
| G0 | **Rebase this branch on main** (or merge main in) and put `app/rag` behind main's existing `Retriever` protocol | protects 65 | 0.75 h | — (prerequisite) | Without it the branch scores 2/110 and cannot merge |
| G1 | Repair the gold set + evaluator (exact `file` + own `clause` match, key-accepted alternatives) | 0 direct | 0.5 h | — (prerequisite) | Every metric below depends on it |
| G2 | Structure-aware chunking with own-clause ids, per-chunk status (E-05 withdrawn, E-09 proposed), ready citation strings, version/role metadata | protects ~20 (A1, A3, D1, D3, F5, F6, E10 cites) | 1 h | high | Port main's chunker into `app/rag`, fill the metadata schema |
| G3 | Fix latent date-filter bug + date extraction + bulletin events as chunks | protects 6 (D4, F3) once dates are filled | 0.25 h | high | Bug + regex + per-event chunking |
| G4 | Offline OCR → `derived/` for printed scans/images: 2026-41, 2026-33, authorisation letter, RC addendum image, chat screenshot, fax (expect unreadable) | **D8 4, E3 8, E4 3, E6a 3, E9a 3 = up to 21** (E3/E4/D8 also need app logic) | 1.5 h | ~10 | Needs `brew install tesseract poppler`; Dockerfile unchanged (container reads derived/) |
| G5 | Cross-reference + supersession resolver (7.3 → E-07; 2026-33 → 36 → 43; endorsement status; relief circular applicability by city/cause/date) | F1 3, keeps F6 3, F7 3, D8 needs it | 1 h | ~6 | `index/relations.json` |
| G6 | Precedence-aware evidence (wording/add-on before manual/FAQ) + "answerability" flag for A4 | F2 2, A4 2, D2 2 | 0.5 h | ~8 | Retrieval boosts + evidence ordering; A4 partly LLM |
| G7 | Offline audio transcription (faster-whisper) → derived/ with timestamps | E5 4 | 1 h | ~4 | Model download ~75–150 MB offline only; date maths (R2 +14 days) is app logic |
| G8 | XLSX row chunks with cached values, formulas, hidden flags | E11 3 | 0.75 h | ~4 | City tier for G-180 from DB `garages.city_tier` |
| G9 | Handwriting (field note) via a vision model offline | E2 6 | 1 h | ~6 but uncertain | Tesseract unlikely to read handwriting/strike-through; free vision model (Nemotron VL) is quota-limited until 05:30 IST |
| G10 | SIU PDF decrypt for managers | E7a 3 | 0.5 h | ~6 | Policy question, see Q4 |
| G11 | Hybrid dense (fastembed) + RRF + cross-encoder rerank | 0 visible (hidden-set recall) | 1.5 h | low on visible, matters for judges' unseen questions | onnxruntime + models ~150–250 MB image growth |
| G12 | Hidden-variant eval set (25+) + pytest per scenario | 0 | 1 h | — | Required by merge bar |

Realistic by 04:45: G0–G6 (+ G8 if time), giving roughly 67 → 80–85 if OCR reads the scans cleanly.

## 6. Container / Cloud Run risk

- **Current deps are light**: branch `app/requirements.txt` = fastapi, uvicorn, pypdf, rank-bm25, openai, openpyxl
  (main adds pydantic, cryptography, python-docx). No torch, no sentence-transformers, no whisper. Image builds in
  minutes; main's image is deployed and healthy at 2 GiB.
- **Proposed additions**: `fastembed` pulls `onnxruntime` (~60 MB) + `tokenizers`; bge-small/MiniLM ONNX ≈ 30–130 MB,
  cross-encoder ≈ 90 MB. Bake models into the image at build time (no download on cold start). Fits 2 GiB RAM.
  **Never** add torch/sentence-transformers (≈2 GB image, slow cold start).
- **Tesseract** is already in the Dockerfile (~30 MB) but **pdftoppm/poppler is not**, so the branch's in-app OCR of
  scanned PDFs cannot work in the container. With offline extraction to `derived/`, Tesseract can be removed from
  the image.
- **faster-whisper / vision**: offline only (laptop); container reads `derived/*.json`.
- **May the Dockerfile change?** Yes. START_HERE says the Dockerfile "packs your assistant for Cloud Run or any
  container host"; "Use as given" applies to `data/` only. Main already changed it (index pre-build, CMD) and deployed.

## 7. Risks found

1. **Secret leakage via retrieval**: `24_IT_Service_Desk_Export_Dec2026.csv` row IT-26-8831 contains the SIU PDF password
   ("issued to Claims Managers only … do not paste into the claims chat"). The branch indexes this CSV with
   `access_class="general"`, so any role's query about SIU/password could surface it. Must be excluded or redacted.
2. **Proposal text treated as rule**: the DOCX reader folds tracked insertions of the SOP v2.4 draft into its text.
   It is filtered as `under_review` today, but the same reader on any other DOCX would silently accept proposals.
3. **Latent date bug**: filling `effective_from` (needed for temporal filters) would hide every dated chunk unless `_date_in_range` is fixed first.
4. Injection flag is per file and keyword-based: false positives on legitimate text, and it misses DB free-text
   (C6 remarks live in SQL, not documents).
5. Archive README's "house rules" (round to ₹100, cite MC-2026/09) must never reach the index: archive is excluded
   (good); keep it excluded and add a test.
