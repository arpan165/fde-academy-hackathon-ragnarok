"""LaneSure claims assistant v0: POST /ask, GET /healthz.

Run from the repository root:
    python -m app.main            (or: uvicorn app.main:app --port 8000)
"""
import json
import logging
import os
import time

from fastapi import FastAPI

from app.core.auth import UnknownRole, build_context
from app.core.schemas import AskRequest, AskResponse

log = logging.getLogger("lanesure")
logging.basicConfig(level=logging.INFO, format="%(message)s")

app = FastAPI(title="LaneSure claims assistant", version="0.1.0")


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.post("/ask", response_model=AskResponse)
def ask(req: AskRequest) -> AskResponse:
    t0 = time.time()
    try:
        ctx = build_context(req.user.id, req.user.role)
    except UnknownRole:
        resp = AskResponse(
            answer="I can't help with this request: the role is not recognised. "
            "Supported roles are customer, claims_executive and claims_manager.",
            value=None,
            sources=["hackathon/API.md, Who may see what"],
            refused=True,
        )
        _log(route="unknown_role", refused=True, t0=t0)
        return resp
    resp = AskResponse(answer="Not implemented yet.", value=None, sources=[], refused=False)
    _log(route="stub", refused=False, t0=t0, role=ctx.role)
    return resp


def _log(t0: float, **fields):
    fields["latency_ms"] = round((time.time() - t0) * 1000)
    log.info(json.dumps(fields, ensure_ascii=False))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
