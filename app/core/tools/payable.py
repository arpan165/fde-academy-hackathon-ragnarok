"""payable tool: role/ownership check, then the pure calculator."""
import datetime as dt

from app.core.auth import AuthContext
from app.core.calculator import calculate_payable, hypothetical_consumables
from app.core.tools.base import NotFound, ToolResult
from app.core.tools.claims import _check_claim_access


def get_payable(ctx: AuthContext, claim_no: str) -> ToolResult:
    claim_no = claim_no.upper()
    _check_claim_access(ctx, claim_no)
    try:
        r = calculate_payable(claim_no)
    except LookupError as e:
        raise NotFound(str(e))
    return ToolResult(data={k: v for k, v in r.items() if k not in ("trace", "sources")},
                      trace=r["trace"], sources=r["sources"], value=r["payable"])


def get_hypothetical_consumables(ctx: AuthContext, start_date: dt.date, consumables: int) -> ToolResult:
    r = hypothetical_consumables(start_date, consumables)
    return ToolResult(data={k: v for k, v in r.items() if k not in ("trace", "sources")},
                      trace=r["trace"], sources=r["sources"], value=r["payable"])
