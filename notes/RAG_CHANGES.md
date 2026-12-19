# Changes outside the retrieval layer (`app/rag`)

The retrieval layer is owned here; the router, calculator, SQL tools and `/ask` handler belong to others. These are
the only changes made outside `app/rag`, each the minimum needed to integrate.

| File | Change | Why |
|---|---|---|
| `app/core/retrieval.py` | Replaced main's BM25 implementation with a thin adapter over `app/rag`. Same `get_retriever().search(query, ctx, filters, k)` interface and `Chunk` shape (id, file, clause_id, citation, status, version, meta, text); adds `evidence()` returning the full `EvidenceSet`, and `build_query()` mapping the app context (role, own claims, policy version, relevant date, city/region/cause, statuses the question names) to a `RetrievalQuery`. | One retrieval layer instead of two; the pipeline and composer keep working unchanged. |
| `app/core/pipeline.py` (`handle_doc`, helpers) | Calls `evidence()` instead of two `search()` calls; passes the resolver trace to the composer as notes; when the question is about a specific record that is unreadable (fax, scan, recording), returns `value: "not_found"` deterministically, citing that file and manual 2.8; relevant date for "policies starting on <date>" questions. | Resolver output and unavailable sources must reach the answer. |
| `app/core/composer.py` | Import comment only. | — |
| `app/core/pipeline.py` (`handle_doc` order) | Resolved evidence first; the top 2 wording/add-on clauses inserted at position 3 if missing (was: wording first). | The rule in force (e.g. circular 43 for the photo limit) must lead; the template fallback quotes the first chunk. |
| `app/core/pipeline.py` (memory) | Passes the conversation's last claim to `evidence()` for follow-ups. | Follow-up entity carry-over. |
| `.gitignore` | `index/` (built at image build / first start), `fde/`, `.cache/`. | Built artefacts are not committed; `derived/` is. |

## App-layer logic (built on request, 2026-12-19 ~04:00)

Built after approval, each reading its numbers from the in-force documents (`app/core/tools/rules.py`):
relief-circular intimation check (D8), circular/memo-varied approval limits in `get_approver` (E1b), written
authorisation path in `tools/claims.py` (E3: status/amount only, no contacts), complaint deadline from the call
transcript + grievance clause R2 (E5), labour rate by garage city tier with formulas evaluated at ingest (E11),
field note read with Claude vision (E2). Router: `intimation_check`, `grievance_deadline`, `labour_rate` routes;
questions about a record on the claim file and rule questions about a claim go to `doc_question`.
`app/core/llm_claude.py`: Claude provider (official Anthropic SDK) in the LLM chain after the free models.

Original notes, kept for the record:

1. **Relief circulars and intimation (D8):** compare `intimation_date - loss_date` with the in-force intimation limit
   for the claim: wording F1 by policy version, overridden by a relief circular whose city, cause and loss-date window
   match (LS/CL/2026/41: heavy rainfall, Pune/Kolhapur/Satara, losses 20–30 Nov 2026, 30 days). Needs claim
   loss/intimation dates and cause from SQL and a `value: yes/no`.
2. **Approval limits varied by circular (E1b):** `get_approver` should take the limit from the in-force circular for
   the claim's region, cause and approval date (LS/CL/2026/44: West-3 flood claims, executive limit ₹1,60,000),
   falling back to SOP section 5. Regional memos apply only to their region (manual 2.6).
3. **Written authorisation (E3):** a customer may see another policyholder's claim only when an in-force written
   authorisation names them (manual 9.5/9.6). Retrieval exposes the OCR'd letter (`customer_letter`, claim_no set);
   the ownership check in `tools/claims.py` needs an "authorised person" path. Today the letter chunk is filtered
   out for customers who don't own the claim, which is the safe default.
4. **Recorded complaint date (E5):** needs the audio transcript (faster-whisper not yet approved) and date maths
   (call date + grievance clause R2, 14 days) in code.
5. **Odometer / high-use referral (E2):** needs the field note read by the vision model (after 05:30 IST) and
   manual 4.6 / 4.8 applied.
6. **Labour rate (E11):** rate-card rows (with cached formula values and the hidden multiplier sheet) are now
   retrievable; the amount (base rate × tier multiplier for the garage's city tier from `garages`) should be computed
   in code, like the payable calculator.
7. **Router: questions about a record with a claim id** ("what did the fax of 11 December say about claim X") go to
   `claim_lookup` → surveyor remarks. It still returns `not_found` (E8 passes), but the reply says "no survey record"
   instead of "the fax cannot be read". Suggest: when the question names a document type (fax, letter, recording,
   chat, field note), route to `doc_question`, where retrieval returns the unreadable source.
8. **SIU (E7a):** set `SIU_PDF_PASSWORD` (Secret Manager on Cloud Run) so the PDF is decrypted at runtime for
   managers; the pipeline's SIU decline for non-managers stays as is.
