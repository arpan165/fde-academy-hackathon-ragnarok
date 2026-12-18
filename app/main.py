"""LaneSure claims assistant v0: POST /ask, GET /healthz.

Run from the repository root:
    python -m app.main            (or: uvicorn app.main:app --port 8000)
"""
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.core.pipeline import answer
from app.core.retrieval import get_retriever
from app.core.schemas import AskRequest, AskResponse

logging.basicConfig(level=logging.INFO, format="%(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(_app):
    get_retriever()  # build or load the chunk index at startup, not on the first question
    yield


app = FastAPI(title="LaneSure claims assistant", version="0.1.0", lifespan=lifespan)


@app.get("/health")
@app.get("/healthz")  # Cloud Run's front end reserves /healthz, so /health is the one that works when deployed
def healthz():
    return {"ok": True}


@app.post("/ask", response_model=AskResponse)
def ask(req: AskRequest) -> AskResponse:
    return AskResponse(**answer(req.question, req.user.id, req.user.role, req.conversation_id))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
