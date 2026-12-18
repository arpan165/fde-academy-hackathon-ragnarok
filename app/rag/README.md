# RAG component

This package is deliberately independent of `POST /ask`. It owns ingestion,
provenance, metadata filtering and retrieval; the application layer can call it
from the router or from internal tools.

## Smoke test

From the repository root:

```bash
python - <<'PY'
from pathlib import Path
from app.rag.ingest import IngestionConfig, ingest_data_room
from app.rag.models import RetrievalQuery
from app.rag.retrieval import HybridRetriever

chunks = ingest_data_room(IngestionConfig(Path("data")))
retriever = HybridRetriever(chunks)
results = retriever.search(
    RetrievalQuery("What is the reporting deadline?", document_roles=("policy_wording", "sop")),
    top_k=5,
)
for result in results:
    print(result.chunk.metadata.source_file, result.chunk.metadata.clause)
PY
```

## Design rules

- SQL remains the source of truth for claim, policy, customer, garage and payment facts.
- Draft, proposed, withdrawn, superseded, stale and foreign documents are excluded by default.
- Every chunk carries source, locator, authority, status, dates, version and extraction metadata.
- The LLM must receive assembled evidence, not an unfiltered vector search result.
- OCR, audio transcription and protected-file handling should add evidence records with
  confidence/unavailable status rather than silently dropping a source.
- Add a semantic embedder and cross-encoder reranker through the constructor hooks in
  `HybridRetriever`; the lexical path remains deterministic for local tests.

## Current boundary

The package extracts readable Markdown, text PDFs, DOCX paragraphs, XLSX sheet rows
and CSV rows. Scanned PDFs and images use optional `tesseract` OCR when available.
When OCR or transcription is unavailable, the package creates an explicit
`media_unavailable` evidence record instead of silently dropping the source. Audio
transcription remains an integration hook because the repository does not prescribe
an external speech-to-text provider.
