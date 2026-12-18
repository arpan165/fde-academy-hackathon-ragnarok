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
    claim = db.one("SELECT claim_no, status, payable_amount, cause, loss_city, intimation_date FROM claims WHERE claim_no = ?",
                   (claim_no,))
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
    import datetime as dt
    from app.core.tools.rules import approval_override_for
    from app.rag.ingest import region_of
    exec_limit, mgr_limit = limits["claims_executive"]["value"], limits["claims_manager"]["value"]
    limit_src = limits["claims_executive"]["source"]
    region = region_of(claim["loss_city"])
    o = approval_override_for(region, claim["cause"],
                              dt.date.fromisoformat(claim["intimation_date"]) if claim["intimation_date"] else None)
    if o:
        exec_limit, mgr_limit = o.exec_limit, o.manager_limit or mgr_limit
        trace.append(f"{o.citations[0]} varies the limits for {claim['cause']} claims in {region}: executive up to "
                     f"{inr(exec_limit)}, manager up to {inr(mgr_limit)}")
        sources = o.citations + sources
        limit_src = o.citations[0]
    if total_loss:
        role, why = "Head of Claims", "every constructive total loss goes to the Head of Claims"
    elif amount <= exec_limit:
        role, why = "Claims Executive", f"{inr(amount)} is within the Claims Executive limit of {inr(exec_limit)}"
    elif amount <= mgr_limit:
        role, why = "Claims Manager", f"{inr(amount)} is above the Claims Executive limit of {inr(exec_limit)} and within {inr(mgr_limit)}"
    else:
        role, why = "Head of Claims", f"{inr(amount)} is above the Claims Manager limit of {inr(mgr_limit)}"
    if o and role != "Head of Claims":
        why += f" set for {region} {claim['cause'].replace('_', ' ')} claims by {o.citations[0].split(',')[0]}"
    trace.append(f"approver: {role}, because {why}")
    if limit_src not in sources:
        sources.insert(0, limit_src)
    sources.append(limits["claims_executive"]["source"])
    return ToolResult(data={"claim_no": claim_no, "amount": amount, "approver": role, "reason": why},
                      trace=trace, sources=sources, value=role)
