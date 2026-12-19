# Who built what (teams of two)

| Person | GitHub handle | What they built | Key commits |
|---|---|---|---|
| Arpan Samariya | arpan165 | v0 `/ask` service (role context, code router, read-only SQL tools, payable calculator, declines, masking guard); merging the RAG branch into one retrieval layer; structure-aware ingestion, embedded Qdrant hybrid search, reranker and supersession resolver; offline OCR / speech-to-text / vision extraction; rule tools; identity checks and rate limiting; Cloud Run deployment; evaluation sets and docs (built with Claude Code) | `db96119` (`/ask` skeleton), `bb6e27f` (calculator), `af7e248` (RAG ingestion + resolver), `fb3cb15` (retrieval eval), `19143f7` (Claude, extraction, rule tools → 110), `393877b` (security), `0e32b96` (challenge set) |
| Tanya Sinha | tanya732 | The first RAG package (`app/rag`: provenance model, ingestion, retrieval API, gold set and evaluator); the Streamlit chatbot UI with voice input served at `/ui`; LangSmith tracing | `447e871` (RAG support), `cceb7ee` (UI), `02eebfe` (LangSmith) |
| Ajay Bundele | achieversclub1980-VSmart | | |
