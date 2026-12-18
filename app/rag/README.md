# RAG component (`app/rag`)

Owns ingestion, provenance metadata, filtering, hybrid retrieval and rule resolution. The app reaches it through
`app/core/retrieval.py` (`evidence()` / `get_retriever()`); see `notes/RAG_CHANGES.md` for the integration points.

```
derived/*.json ──┐ (offline OCR / vision / audio, committed)
data/documents ──┴─> ingest.py ──> chunks (+ metadata) ──> relations.py (graph) ──┐
                                        │                                         │
                                        ├─> BM25 (synonyms, stemming)             │
                                        └─> Qdrant embedded + fastembed bge-small │
question + role + claim context ─> hard filters ─> BM25 ∪ dense ─> RRF ─> boosts ─> cross-encoder rerank
                                 ─> resolver (in force on the right date/region/cause, amendments, cross-refs)
                                 ─> EvidenceSet(chunks, citations, resolver_trace, unavailable_sources)
```

## Commands

```bash
python -m app.rag.extract                       # offline: Tesseract/Poppler OCR -> derived/ (laptop only)
python -m app.rag.extract --vision SV-26-0002811_field_note.jpg   # offline: free vision model for handwriting
PYTHONPATH=. python tools/evaluate_retrieval.py # metrics (visible + hidden sets)
python -m pytest -q tests/test_rag.py tests/test_rag_scenarios.py
```

The index (`index/chunks.jsonl`, `index/relations.json`, `index/qdrant/`, `index/models/`) is built at Docker build
time and rebuilt automatically when data, derived records or this package change. `RAG_DENSE=0` / `RAG_RERANK=0`
switch the dense search / reranker off (BM25-only fallback also happens automatically if a model cannot load).

## Design rules

- Every chunk carries: source, own locator (clause/section/schedule/endorsement/paragraph/item/sheet!range/page/mm:ss),
  role, authority tier, status, issued/effective dates and the date its window applies to (loss, intimation, decision),
  wording version, region/city/cause, claim/policy/garage ids, extraction method and confidence, access class,
  sensitive fields, injection flag, parent and relations. Empty filter fields carry a reason.
- Draft, proposed, withdrawn, superseded, stale, foreign and archived chunks never answer a current question unless the
  question names them (e.g. "the FAQ says…"). Conflicts are resolved by parsed relations, never by similarity.
- Records about a claim (emails, letters, chats, faxes, recordings, SIU) are evidence only for that claim, and for a
  customer only when it is their own claim. SIU text exists only at runtime for claims managers.
- Unreadable sources are returned as `unavailable_sources`, so the app answers "not available" instead of guessing.
- Text inside documents is data: chunks addressing an AI are flagged; archive "house rules" are never indexed.
- Contacts in returned evidence are masked for non-managers; full Aadhaar/PAN never enters `derived/` or the index.
