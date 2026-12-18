"""The /ask contract from hackathon/API.md. A missing question or wrong types give 422; a missing user, id or role
is a 401 and an unknown role a 403, decided by app/security/identity.py."""
from typing import Any

from pydantic import BaseModel, Field


class User(BaseModel):
    id: str | None = None
    role: str | None = None


class AskRequest(BaseModel):
    question: str = Field(min_length=1)
    user: User | None = None
    conversation_id: str | None = None


class AskResponse(BaseModel):
    answer: str
    value: Any = None  # number, count, yes/no, status, role, rate, period, time, date, "not_found" or null
    sources: list[str] = []
    refused: bool = False
