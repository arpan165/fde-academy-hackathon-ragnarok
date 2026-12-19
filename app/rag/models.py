from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

# Status vocabulary used for hard filtering. Anything not in IN_FORCE is excluded from "current" questions
# unless the question names it or asks to compare.
STATUSES = ("in_force", "superseded", "withdrawn", "draft", "proposed", "stale", "foreign", "archived", "unavailable")
NOT_CURRENT = frozenset({"superseded", "withdrawn", "draft", "proposed", "stale", "foreign", "archived"})


@dataclass(frozen=True)
class EvidenceMetadata:
    """Provenance and applicability metadata attached to every retrievable chunk.

    Fields used for filtering (status, effective_from/to, policy_version, region, city, claim_cause, access_class,
    insurer) are either filled or have an entry in `null_reasons` saying why they are empty.
    """

    source_id: str
    source_file: str
    source_path: str
    document_role: str          # policy_wording, addon_wording, sop, manual, circular, bulletin, faq, brochure, ...
    evidence_type: str          # rule, definition, event, table_row, record, transcript, unavailable, proposal
    authority_tier: int         # 1 = wording (prevails) ... 7 = not LaneSure / archive
    status: str                 # see STATUSES
    insurer: str = "LaneSure"
    issued_date: str | None = None
    effective_from: str | None = None
    effective_to: str | None = None
    version: str | None = None
    policy_version: str | None = None
    region: str | None = None
    city: str | None = None
    claim_cause: str | None = None
    claim_no: str | None = None
    policy_no: str | None = None
    garage_id: str | None = None
    page: int | None = None
    section: str | None = None
    clause: str | None = None   # the chunk's own locator label, e.g. "clause C4A", "section 7.3", "Schedule A"
    sheet: str | None = None
    cell_range: str | None = None
    timestamp: str | None = None
    context: str | None = None  # heading the chunk sits under, e.g. "Part G. No Claim Bonus"
    window_basis: str | None = None   # "loss_date" | "intimation_date" | None (= the decision date, today)
    extraction_method: str = "direct"
    extraction_confidence: str = "high"   # high | medium | low | none
    access_class: str = "internal"        # public | internal | siu_restricted
    sensitive_fields: tuple[str, ...] = ()
    prompt_injection_flag: bool = False
    parent_id: str | None = None
    relations: tuple[tuple[str, str], ...] = ()   # (relation, target) e.g. ("amends", "16_Motor_Claims_Manual_2026.pdf#section 7.3")
    null_reasons: tuple[tuple[str, str], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    text: str
    metadata: EvidenceMetadata
    ordinal: int = 0

    @property
    def citation(self) -> str:
        """Ready source string: '<file>, <clause|section|table|page|sheet!range|mm:ss>'."""
        m = self.metadata
        if m.sheet:
            loc = f"sheet {m.sheet}" + (f"!{m.cell_range}" if m.cell_range else "")
        elif m.timestamp:
            loc = m.timestamp
        elif m.clause:
            loc = m.clause
        elif m.page:
            loc = f"page {m.page}"
        else:
            return m.source_file
        return f"{m.source_file}, {loc}"

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["metadata"] = self.metadata.to_dict()
        return result

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Chunk":
        meta = dict(d["metadata"])
        for key in ("sensitive_fields",):
            meta[key] = tuple(meta.get(key) or ())
        for key in ("relations", "null_reasons"):
            meta[key] = tuple(tuple(x) for x in meta.get(key) or ())
        return Chunk(chunk_id=d["chunk_id"], text=d["text"], metadata=EvidenceMetadata(**meta), ordinal=d.get("ordinal", 0))


@dataclass(frozen=True)
class RetrievalQuery:
    text: str
    as_of: date = date(2026, 12, 18)
    policy_version: str | None = None
    city: str | None = None
    region: str | None = None
    claim_cause: str | None = None
    claim_no: str | None = None
    policy_no: str | None = None
    garage_id: str | None = None
    allowed_roles: tuple[str, ...] = ()
    include_drafts: bool = False
    include_restricted: bool = False
    document_roles: tuple[str, ...] = ()
    include_statuses: tuple[str, ...] = ()   # statuses the question explicitly names (e.g. "stale" when it cites the FAQ)
    insurers: tuple[str, ...] = ("LaneSure",)
    user_role: str = "claims_executive"
    own_claim_ids: frozenset[str] = frozenset()
    loss_date: date | None = None         # when a claim is known: rule windows "for losses between ..." use this
    intimation_date: date | None = None   # rule windows "claims intimated on or after ..." use this


@dataclass(frozen=True)
class RetrievalResult:
    chunk: Chunk
    score: float
    lexical_score: float = 0.0
    semantic_score: float = 0.0
    rerank_score: float = 0.0
    reason: str = ""


@dataclass
class EvidenceSet:
    """What the app gets back from retrieve(): ranked evidence plus how rules were resolved."""

    chunks: list[RetrievalResult] = field(default_factory=list)
    citations: list[str] = field(default_factory=list)
    resolver_trace: list[str] = field(default_factory=list)
    unavailable_sources: list[dict[str, str]] = field(default_factory=list)  # {"source", "reason"}
