# Packs your assistant and LaneSure's data into one container for Google Cloud Run or any container host.
FROM python:3.12-slim
# Tesseract reads scanned pages. Remove it if you use a vision model instead.
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr && rm -rf /var/lib/apt/lists/*
WORKDIR /srv
COPY app/requirements.txt app/requirements.txt
RUN pip install --no-cache-dir -r app/requirements.txt
COPY . .
# Build the chunk index once at image build time so a cold start only loads it.
RUN python -c "from app.core.retrieval import build_chunks; c, t = build_chunks(); print(len(c), 'chunks;', len(t), 'files TODO')"
# Set your keys and LLM_CHAIN as secrets or environment variables on your host, never in this file.
CMD ["python", "-m", "app.main"]
