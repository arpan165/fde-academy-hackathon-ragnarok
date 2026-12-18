from dataclasses import dataclass, field
from typing import Any


@dataclass
class ToolResult:
    data: Any
    trace: list[str] = field(default_factory=list)   # human-readable steps, shown to the composer
    sources: list[str] = field(default_factory=list)  # "file, clause" or "database: tables"
    value: Any = None                                  # the short answer, set by code


class AccessDenied(Exception):
    """Raised inside a tool before any protected row is returned."""

    def __init__(self, reason: str, rule: str):
        super().__init__(reason)
        self.reason = reason
        self.rule = rule


class NotFound(Exception):
    pass


SOP_PRIVACY = "04_Claims_Desk_SOP.docx, section 2"
MANUAL_PRIVACY = "16_Motor_Claims_Manual_2026.pdf, section 9.1"
