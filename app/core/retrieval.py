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
                city: str | None = None, cause: str | None = None, loss_date: dt.date | None = None,
                intimation_date: dt.date | None = None) -> RetrievalQuery:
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
        loss_date=loss_date or (as_of if as_of and as_of <= TODAY else None), intimation_date=intimation_date,
    )


class RagAdapter:
    def search(self, query: str, ctx: AuthContext, filters: dict | None = None, k: int = 5) -> list[Chunk]:
        res = get_hybrid().search(build_query(query, ctx, filters), top_k=k)
        return [Chunk.from_rag(r.chunk) for r in res if r.chunk.metadata.status != "unavailable"]


_adapter = RagAdapter()


def get_retriever() -> RagAdapter:
    get_hybrid()
    return _adapter


ADDON_TERMS = {"ZD": "Nil Depreciation add-on", "CON": "Consumables add-on", "EP": "Engine Protect add-on water engine"}


def claim_context(question: str, ctx: AuthContext, claim_no: str | None = None) -> dict:
    """When the question (or the conversation) names a claim the user may see: its policy's wording version, loss
    date, city, cause, and the add-ons on the policy as extra search terms."""
    from app.core import db
    from app.core.calculator import resolve_policy_version
    m = re.search(r"\bCL-\d{2}-\d{7}\b", question.upper())
    claim = m.group(0) if m else claim_no
    if not claim or not ctx.can_see_claim(claim):
        return {}
    row = db.one("SELECT c.loss_date, c.intimation_date, c.loss_city, c.cause, p.start_date, p.addons FROM claims c "
                 "JOIN policies p ON p.policy_no = c.policy_no WHERE c.claim_no = ?", (claim,))
    if not row:
        return {}
    out = {"loss_date": dt.date.fromisoformat(row["loss_date"]), "city": row["loss_city"],
           "intimation_date": dt.date.fromisoformat(row["intimation_date"]) if row["intimation_date"] else None,
           "cause": "flood" if (row["cause"] or "").startswith("flood") else row["cause"],
           "expand": " ".join(ADDON_TERMS[a.strip()] for a in (row["addons"] or "").split(",") if a.strip() in ADDON_TERMS)}
    try:
        out["version"] = resolve_policy_version(row["start_date"])
    except ValueError:
        pass
    return out


def evidence(question: str, ctx: AuthContext, filters: dict | None = None, k: int = 6, claim_no: str | None = None,
             **context) -> EvidenceSet:
    cc = claim_context(question, ctx, claim_no)
    expand = cc.pop("expand", "")
    f = dict(filters or {})
    if cc.get("version"):
        f["version"] = cc.pop("version")
    else:
        cc.pop("version", None)
    for key, val in cc.items():
        if context.get(key) is None:
            context[key] = val
    q = build_query(question, ctx, f, **context)
    ev = get_hybrid().retrieve(question, q, k=k)
    claim = (re.search(r"\bCL-\d{2}-\d{7}\b", question.upper()) or [None])[0] or claim_no
    if claim and ctx.can_see_claim(claim):
        # The claim file: records about this claim (letters, chats, field notes, recordings) are evidence for any
        # question about it, even when the question does not name the record ("does it need a physical survey?").
        from app.rag.models import RetrievalResult
        from app.rag.retrieval import allowed, mask_for_role
        have = {x.chunk.chunk_id for x in ev.chunks}
        recs = [c for c in get_hybrid().chunks if c.metadata.claim_no == claim and c.chunk_id not in have
                and c.metadata.document_role in ("customer_chat", "customer_letter", "field_note", "call_recording",
                                                 "fax", "siu_report") and c.metadata.status != "unavailable"
                and allowed(c, RetrievalQuery(**{**q.__dict__, "text": claim}))[0]]
        ev.chunks = ev.chunks[:5] + [RetrievalResult(chunk=mask_for_role(c, ctx.role), score=0.0, reason="claim file")
                                     for c in recs[:3]] + ev.chunks[5:]
        ev.citations = list(dict.fromkeys(x.chunk.citation for x in ev.chunks))
    if expand and AMOUNT_Q.search(question):
        # The claim's add-ons matter only for amount questions: add their best clauses beside the main evidence.
        extra = get_hybrid().retrieve(question, RetrievalQuery(**{**q.__dict__, "text": f"{expand} {question}"}), k=3)
        have = {x.chunk.citation for x in ev.chunks}
        add = [x for x in extra.chunks[:2] if x.chunk.citation not in have]
        ev.chunks = ev.chunks[:4] + add + ev.chunks[4:]
        ev.citations = list(dict.fromkeys(x.chunk.citation for x in ev.chunks))
    return ev


AMOUNT_Q = re.compile(r"\b(pay|payable|paid|owe|amount|calculate|work out|depreciation|deduct|cover|covered|admissible)\w*", re.I)


__all__ = ["Chunk", "Retriever", "get_retriever", "evidence", "build_query", "tokenize", "REGIONS"]
