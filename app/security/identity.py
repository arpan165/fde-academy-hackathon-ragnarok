"""Identity and role from the request payload, as a FastAPI dependency on /ask.

    missing user / blank user.id / missing user.role -> 401 {"error": "unauthenticated", ...}
    role not one of customer | claims_executive | claims_manager (case/space-normalised) -> 403 {"error": "forbidden", ...}
    otherwise -> a frozen AuthContext (unknown customer / mismatched staff id -> verified=False; the pipeline then
    returns 200 refused with a safe message, without revealing whether the id exists)

A malformed body (no question, wrong types) is still a 422 from FastAPI's validation.
"""
from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse

from app.core.auth import AuthContext, UnknownRole, build_context, normalise_role
from app.core.config import ROLES
from app.core.schemas import AskRequest


class IdentityError(Exception):
    def __init__(self, status: int, error: str, detail: str):
        self.status, self.error, self.detail = status, error, detail


def require_identity(req: AskRequest) -> AuthContext:
    u = req.user
    if u is None or not (u.id or "").strip() or u.role is None or not str(u.role).strip():
        raise IdentityError(401, "unauthenticated", "user.id and user.role are required")
    if normalise_role(u.role) not in ROLES:
        raise IdentityError(403, "forbidden", "unknown role")
    try:
        return build_context(u.id, u.role)
    except UnknownRole:
        raise IdentityError(403, "forbidden", "unknown role")


async def identity_error_handler(_request: Request, exc: IdentityError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content={"error": exc.error, "detail": exc.detail})
