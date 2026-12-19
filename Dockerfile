# Packs the assistant and LaneSure's data into one container for Google Cloud Run or any container host.
# OCR / audio / vision run offline (python -m app.rag.extract) and are committed in derived/; the image only reads them.
FROM python:3.12-slim
WORKDIR /srv
ENV PYTHONUNBUFFERED=1 FASTEMBED_CACHE_PATH=/srv/index/models RAG_INDEX_DIR=/srv/index
COPY app/requirements.txt app/requirements.txt
RUN pip install --no-cache-dir -r app/requirements.txt
COPY . .
# Build chunks, relations and the embedded Qdrant index, and bake the ONNX models, so a cold start only loads them.
RUN python -c "from pathlib import Path; from app.rag.retrieval import build_index, Reranker; \
c, d = build_index(Path('data')); print(len(c), 'chunks; dense', bool(d and d.ok)); \
Reranker().scores('warm up', c[:2])"
# Set keys and SIU_PDF_PASSWORD as secrets or environment variables on the host, never in this file.
CMD ["python", "-m", "app.main"]
