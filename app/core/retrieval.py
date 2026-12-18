"""Adapter between the app and the retrieval layer in app/rag.

The pipeline and composer keep their original interface (get_retriever().search(...) returning Chunk objects with
id/file/clause_id/citation/status/version/meta/text); evidence() exposes the full EvidenceSet (resolver trace and
unavailable sources). All retrieval logic lives in app/rag.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Protocol

from app.core.auth import AuthContext
from app.core.config import TODAY
from app.rag.ingest import CITIES, REGIONS, region_of
from app.rag.models import Chunk as RagChunk
from app.rag.models import EvidenceSet, RetrievalQuery
from app.rag.retrieval import get_hybrid, tokenize  # noqa: F401  (tokenize re-exported for tests)


@dataclass
class Chunk:
    id: str
    file: str
    clause_id: str | None
    page: int | None
    text: str
    doc_type: str = "other"
    version: str | None = None
    status: str = "in_force"
    restricted: bool = False
    meta: dict = field(default_factory=dict)
    citation: str = ""

    @staticmethod
    def from_rag(c: RagChunk) -> "Chunk":
        m = c.metadata
        return Chunk(id=c.chunk_id, file=m.source_file, clause_id=m.clause or (f"sheet {m.sheet}" if m.sheet else None),
                     page=m.page, text=c.text, doc_type=m.document_role, version=m.policy_version, status=m.status,
                     restricted=m.access_class == "siu_restricted",
                     meta={"context": m.context, "effective_from": m.effective_from, "confidence": m.extraction_confidence,
                           "method": m.extraction_method, "injection": m.prompt_injection_flag},
                     citation=c.citation)


class Retriever(Protocol):
    def search(self, query: str, ctx: AuthContext, filters: dict | None = None, k: int = 5) -> list[Chunk]: ...


ROLE_MAP = {"wording": "policy_wording", "addon_wording": "addon_wording"}


def build_query(question: str, ctx: AuthContext, filters: dict | None = None, *, as_of: dt.date | None = None,
                city: str | None = None, cause: str | None = None) -> RetrievalQuery:
    f = filters or {}
    ql = question.lower()
    if city is None:
        cities = [c for c in CITIES if re.search(rf"\b{c.lower()}\b", ql)]
        city = cities[0] if len(cities) == 1 else None
    if cause is None:
        cause = "flood" if re.search(r"\bflood|waterlog|heavy rain", ql) else "collision" if re.search(r"\bcollision|accident|hit\b", ql) else None
    include = []
    if re.search(r"\bfaq\b|brochure|website", ql):
        include.append("stale")
    if re.search(r"\bdraft\b|\bproposed\b|tracked change|under review", ql):
        include += ["draft", "proposed"]
    if re.search(r"sahyadri|other insurer|another insurer", ql):
        include.append("foreign")
    if as_of and as_of > TODAY:
        include.append("future")
    return RetrievalQuery(
        text=question, as_of=as_of or TODAY, policy_version=f.get("version"), city=city,
        region=region_of(city) if city else None, claim_cause=cause,
        document_roles=tuple(ROLE_MAP.get(d, d) for d in f.get("doc_types") or ()),
        include_statuses=tuple(include), insurers=("LaneSure", "Sahyadri") if "foreign" in include else ("LaneSure",),
        user_role=ctx.role, own_claim_ids=frozenset(ctx.own_claim_ids),
    )


class RagAdapter:
    def search(self, query: str, ctx: AuthContext, filters: dict | None = None, k: int = 5) -> list[Chunk]:
        res = get_hybrid().search(build_query(query, ctx, filters), top_k=k)
        return [Chunk.from_rag(r.chunk) for r in res if r.chunk.metadata.status != "unavailable"]


_adapter = RagAdapter()


def get_retriever() -> RagAdapter:
    get_hybrid()
    return _adapter


def evidence(question: str, ctx: AuthContext, filters: dict | None = None, k: int = 6, **context) -> EvidenceSet:
    return get_hybrid().retrieve(question, build_query(question, ctx, filters, **context), k=k)


__all__ = ["Chunk", "Retriever", "get_retriever", "evidence", "build_query", "tokenize", "REGIONS"]
