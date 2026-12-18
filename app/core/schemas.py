"""The /ask contract from hackathon/API.md. Missing or mistyped fields give 422; role is checked in code."""
from typing import Any

from pydantic import BaseModel, Field


class User(BaseModel):
    id: str = Field(min_length=1)
    role: str


class AskRequest(BaseModel):
    question: str = Field(min_length=1)
    user: User
    conversation_id: str | None = None


class AskResponse(BaseModel):
    answer: str
    value: Any = None  # number, count, yes/no, status, role, rate, period, time, date, "not_found" or null
    sources: list[str] = []
    refused: bool = False
