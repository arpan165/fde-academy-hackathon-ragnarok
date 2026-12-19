"""get_claim and search_claims. Ownership and role are checked before rows are read or returned."""
from app.core import db
from app.core.auth import AuthContext
from app.core.guard import mask
from app.core.tools.base import SOP_PRIVACY, AccessDenied, NotFound, ToolResult

STATUSES = ("intimated", "surveyed", "assessed", "approved", "settled", "rejected", "referred")
OPEN_STATUSES = ("intimated", "surveyed", "assessed", "approved", "referred")


def authorisation_for(ctx: AuthContext, claim_no: str) -> str | None:
    """A customer named in a written authorisation from the policyholder for this claim (manual 9.5/9.6) may see its
    status and payable amount. Returns the letter's citation, or None."""
    import re
    if not ctx.is_customer:
        return None
    me = db.one("SELECT full_name FROM customers WHERE customer_id = ?", (ctx.user_id,))
    if not me:
        return None
    from app.rag.retrieval import get_hybrid
    for c in get_hybrid().chunks:
        m = c.metadata
        if m.document_role == "customer_letter" and m.claim_no == claim_no and m.status != "unavailable":
            named = re.search(r"I authorise (?:my \w+, )?(?:Mr|Mrs|Ms|Miss|Dr)\.? ([A-Z][a-z]+(?: [A-Z][a-z]+)+)", c.text)
            signed = re.search(r"Yours (?:faithfully|sincerely)", c.text)
            if named and signed and named.group(1).lower() == me["full_name"].lower() and claim_no in c.text:
                return c.citation
    return None


def _check_claim_access(ctx: AuthContext, claim_no: str):
    if ctx.is_customer and not ctx.owns_claim(claim_no) and authorisation_for(ctx, claim_no):
        return
    if not ctx.can_see_claim(claim_no):
        # Same reply whether or not the claim exists, so a customer cannot probe other claim numbers.
        raise AccessDenied("This claim is not on your policies, so I can't share its details.", SOP_PRIVACY)


def get_claim(ctx: AuthContext, claim_no: str) -> ToolResult:
    claim_no = claim_no.upper()
    _check_claim_access(ctx, claim_no)
    claim = db.one("SELECT * FROM claims WHERE claim_no = ?", (claim_no,))
    if not claim:
        raise NotFound(f"No claim {claim_no} in LaneSure's records.")
    policy = db.one("SELECT * FROM policies WHERE policy_no = ?", (claim["policy_no"],))
    customer = db.one("SELECT customer_id, full_name, phone, email, city FROM customers WHERE customer_id = ?",
                      (policy["customer_id"],))
    surveys = db.rows("SELECT survey_id, survey_type, survey_date, remarks FROM surveys WHERE claim_no = ?", (claim_no,))
    payments = db.rows("SELECT paid_on, amount, paid_to FROM payments WHERE claim_no = ?", (claim_no,))
    items = db.rows("SELECT part_name, material, category, action, part_cost, labour_cost FROM claim_items WHERE claim_no = ?",
                    (claim_no,))
    if not ctx.is_manager:
        claim.pop("fraud_flag", None)  # SIU/fraud data only for managers
    if ctx.is_customer:  # no internal notes or approvals for customers, even on their own claim
        claim.pop("approver_id", None)
        surveys = [{k: v for k, v in s.items() if k != "remarks"} for s in surveys]
    own = ctx.is_customer and ctx.owns_claim(claim_no)
    via_letter = authorisation_for(ctx, claim_no) if ctx.is_customer and not own else None
    if not ctx.is_manager and not own:
        customer = {**customer, "phone": mask(customer["phone"], ctx), "email": mask(customer["email"], ctx)}
    tables = ["claims", "policies", "customers"] + (["surveys"] if surveys else []) + (["payments"] if payments else [])
    if via_letter:  # an authorised person sees status and amount only, never contacts or IDs
        customer = {"customer_id": customer["customer_id"], "full_name": customer["full_name"]}
        surveys = []
    return ToolResult(
        data={"claim": claim, "policy": policy, "policyholder": customer, "surveys": surveys,
              "payments": payments, "items": items},
        trace=[f"claim {claim_no}: status {claim['status']}, policy {claim['policy_no']}"],
        sources=([via_letter] if via_letter else []) + ["database: " + ", ".join(tables)],
        value=claim["status"],
    )


ALLOWED_FILTERS = {"status", "loss_city", "cause", "mode", "garage_id", "date_from", "date_to", "policy_no"}


def search_claims(ctx: AuthContext, count_only: bool = True, limit: int = 50, **filters) -> ToolResult:
    unknown = set(filters) - ALLOWED_FILTERS
    if unknown:
        raise ValueError(f"filters not allowed: {sorted(unknown)}")
    where, params = [], []
    for col in ("status", "loss_city", "cause", "mode", "garage_id", "policy_no"):
        v = filters.get(col)
        if v is None:
            continue
        if isinstance(v, (list, tuple)):
            where.append(f"c.{col} IN ({','.join('?' * len(v))})")
            params += list(v)
        else:
            where.append(f"LOWER(c.{col}) = LOWER(?)")
            params.append(v)
    if filters.get("date_from"):
        where.append("c.loss_date >= ?"); params.append(str(filters["date_from"]))
    if filters.get("date_to"):
        where.append("c.loss_date <= ?"); params.append(str(filters["date_to"]))
    if ctx.is_customer:  # customers only ever see their own claims
        where.append("p.customer_id = ?"); params.append(ctx.user_id)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    base = f"FROM claims c JOIN policies p ON p.policy_no = c.policy_no{clause}"
    n = db.one(f"SELECT COUNT(*) AS n {base}", tuple(params))["n"]
    listing = [] if count_only else db.rows(
        f"SELECT c.claim_no, c.status, c.loss_date, c.loss_city {base} ORDER BY c.loss_date DESC LIMIT ?",
        tuple(params) + (int(limit),))
    desc = ", ".join(f"{k}={v}" for k, v in filters.items() if v is not None) or "all claims"
    return ToolResult(data={"count": n, "claims": listing, "filters": filters},
                      trace=[f"count of claims where {desc}: {n}"],
                      sources=["database: claims" + (", policies" if ctx.is_customer else "")],
                      value=n)


def known_cities() -> list[str]:
    return [r["loss_city"] for r in db.rows("SELECT DISTINCT loss_city FROM claims WHERE loss_city IS NOT NULL")]
