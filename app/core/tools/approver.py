"""get_approver: who may approve the payable amount on a claim (SOP section 5, manual section 8)."""
from app.core import db
from app.core.auth import AuthContext
from app.core.calculator import calculate_payable
from app.core.fmt import inr
from app.core.rates import RATES
from app.core.tools.base import NotFound, ToolResult
from app.core.tools.claims import _check_claim_access


def get_approver(ctx: AuthContext, claim_no: str) -> ToolResult:
    claim_no = claim_no.upper()
    _check_claim_access(ctx, claim_no)
    claim = db.one("SELECT claim_no, status, payable_amount, cause, loss_city FROM claims WHERE claim_no = ?", (claim_no,))
    if not claim:
        raise NotFound(f"No claim {claim_no} in LaneSure's records.")
    limits = RATES["approval_limits"]
    trace, sources = [], ["database: claims"]
    calc = calculate_payable(claim_no)  # also tells us whether this is a constructive total loss
    total_loss = calc["total_loss"]
    if claim["payable_amount"] is not None:  # manual 8.2: authority follows the payable amount
        amount = claim["payable_amount"]
        trace.append(f"payable amount on record: {amount}")
    else:
        amount = calc["payable"]
        trace.append(f"payable amount not yet on record; calculated {amount} under wording {calc['wording_version']}")
        sources += calc["sources"]
    # TODO(v1): circulars that vary the limits (e.g. scanned LS-CL-2026-44 for flood claims in Region West-3).
    if total_loss:
        role, why = "Head of Claims", "every constructive total loss goes to the Head of Claims"
    elif amount <= limits["claims_executive"]["value"]:
        role, why = "Claims Executive", f"{inr(amount)} is within the Claims Executive limit of {inr(limits['claims_executive']['value'])}"
    elif amount <= limits["claims_manager"]["value"]:
        role, why = "Claims Manager", f"{inr(amount)} is above {inr(limits['claims_executive']['value'])} and within {inr(limits['claims_manager']['value'])}"
    else:
        role, why = "Head of Claims", f"{inr(amount)} is above the Claims Manager limit of {inr(limits['claims_manager']['value'])}"
    trace.append(f"approver: {role}, because {why}")
    sources.insert(0, limits["claims_executive"]["source"])
    return ToolResult(data={"claim_no": claim_no, "amount": amount, "approver": role, "reason": why},
                      trace=trace, sources=sources, value=role)
