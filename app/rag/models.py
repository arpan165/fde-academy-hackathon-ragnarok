from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any


@dataclass(frozen=True)
class EvidenceMetadata:
    """Provenance and applicability metadata attached to every retrievable chunk."""

    source_id: str
    source_file: str
    source_path: str
    document_role: str
    evidence_type: str
    authority_tier: int
    status: str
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
    clause: str | None = None
    sheet: str | None = None
    cell_range: str | None = None
    timestamp: str | None = None
    extraction_method: str = "direct"
    extraction_confidence: str = "high"
    access_class: str = "general"
    sensitive_fields: tuple[str, ...] = ()
    prompt_injection_flag: bool = False
    parent_id: str | None = None
    relations: tuple[tuple[str, str], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    text: str
    metadata: EvidenceMetadata
    ordinal: int = 0

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["metadata"] = self.metadata.to_dict()
        return result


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


@dataclass(frozen=True)
class RetrievalResult:
    chunk: Chunk
    score: float
    lexical_score: float = 0.0
    semantic_score: float = 0.0
    rerank_score: float = 0.0
    reason: str = ""

