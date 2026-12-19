"""LaneSure claims assistant v0: POST /ask, GET /healthz, and the Streamlit UI at /ui (app/ui_proxy.py).

Run from the repository root:
    python -m app.main            (or: uvicorn app.main:app --port 8000)
"""
import logging
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI

from app.core.auth import AuthContext
from app.core.pipeline import answer
from app.core.retrieval import get_retriever
from app.core.schemas import AskRequest, AskResponse
from app import ui_proxy
from app.security.identity import IdentityError, identity_error_handler, require_identity
from app.security.ratelimit import RateLimitMiddleware

logging.basicConfig(level=logging.INFO, format="%(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(_app):
    ui_proxy.start()  # Streamlit child process boots while the index loads
    get_retriever()  # build or load the chunk index at startup, not on the first question
    yield
    ui_proxy.stop()


app = FastAPI(title="LaneSure claims assistant", version="0.2.0", lifespan=lifespan)
app.add_exception_handler(IdentityError, identity_error_handler)
app.add_middleware(RateLimitMiddleware)  # /ask and /chat/ask only; health endpoints are never limited
app.include_router(ui_proxy.router)  # /ui -> Streamlit


@app.get("/health")
@app.get("/healthz")  # Cloud Run's front end reserves /healthz, so /health is the one that works when deployed
def healthz():
    return {"ok": True}


@app.get("/readyz")
def readyz():
    from app.rag.retrieval import get_hybrid
    r = get_hybrid()
    return {"ok": bool(r.chunks), "chunks": len(r.chunks), "dense": bool(r.dense and r.dense.ok)}


@app.post("/ask", response_model=AskResponse)
def ask(req: AskRequest, ctx: AuthContext = Depends(require_identity)) -> AskResponse:
    return AskResponse(**answer(req.question, ctx, req.conversation_id))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
