# Evaluation

## Scorecard

### v0 run, 2026-12-19 00:51 IST (commit e157f95, local `http://127.0.0.1:8000/ask`)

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

[How you measured retrieval, separately from the final answers. At least:
- a retrieval test set: questions from `eval/`, each with the file and clause that decide it
- the share of those questions whose deciding clause is in your top 5 results (recall at 5), and in your top 1
- the same numbers broken down by kind of source: text PDF, scan, image, audio, spreadsheet, Word
- one retrieval change you measured, such as adding embeddings, a reranker, metadata filters or cross-reference following, with the numbers before and after]

## Your own tests

[How many questions you added in `eval/`, why you chose them, and the one command that runs them.]

## One improvement you measured

| What you changed | Points before | Points after | Kept? |
|---|---|---|---|
| Case-insensitive "not available" detection; write-action declines only for requests addressed to the assistant; prefix keyword matching for routing; governing wording chunks always lead the LLM material (commit e157f95). D1, E10 and F4 now pass (+6); D2 regressed (-2): its answer is still right but the add-on clause dropped out of the cited sources | 63 | 67 | Yes, D2 fix planned |

## Anything else you measured (optional)

[Answer time, cost per answer, OCR accuracy, or a RAGAS, DeepEval or promptfoo run.]
