"""Payable amount, computed in code only. Every step goes into the trace; the LLM never does arithmetic.

Order (clause C8 of every wording): parts less depreciation; plus labour; plus consumables where C4 allows;
less the compulsory deductible; less the voluntary deductible; rounded to the nearest rupee, never below zero.
Constructive total loss (C7): repair estimate before depreciation (parts + consumables + labour) above 75% of
IDV -> IDV less both deductibles.

TODO(after v0, see deferred decisions):
  - Add-on clause N4: Nil Depreciation sold on a car over 5 years old at policy start is applied as recorded.
  - Exception E4: flood_engine losses without Engine Protect do not yet exclude engine items.
  - Circulars that vary rules for a period/region are not yet applied.
"""
import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

from app.core import db
from app.core.rates import RATES

W = RATES["wordings"]
ZD = RATES["addons"]["ZD"]


def resolve_policy_version(start_date: dt.date | str) -> str:
    """Clause A1/A2 of each wording: the policy start date picks the wording for the whole policy year."""
    if isinstance(start_date, str):
        start_date = dt.date.fromisoformat(start_date)
    for v in sorted(W, key=lambda k: W[k]["applies"]["from"], reverse=True):
        if start_date >= dt.date.fromisoformat(W[v]["applies"]["from"]):
            return v
    raise ValueError(f"no LaneSure wording in the data covers a policy starting {start_date}")


def completed_months(first_reg: dt.date, loss: dt.date) -> int:
    """Clause B5: completed months from first registration to the date of loss."""
    m = (loss.year - first_reg.year) * 12 + loss.month - first_reg.month
    return m - 1 if loss.day < first_reg.day else m


def metal_rate(version: str, months: int) -> int:
    for limit, rate in W[version]["metal_by_age_months"]["bands"]:
        if limit is None or months <= limit:
            return rate
    raise AssertionError("bands must end with an open band")


def part_rate(version: str, material: str, months: int) -> int:
    material = material.lower()
    if material == "metal":
        return metal_rate(version, months)
    flat = W[version]["depreciation_flat"]
    if material not in flat:
        raise ValueError(f"no depreciation rate for material '{material}' in wording {version}")
    return flat[material]


def compulsory_deductible(version: str, engine_cc: int) -> int:
    for limit, amount in W[version]["compulsory_deductible"]["bands"]:
        if limit is None or engine_cc <= limit:
            return amount
    raise AssertionError("bands must end with an open band")


def consumables_payable(version: str, has_con: bool, amount: int) -> tuple[int, str]:
    if not has_con:
        return 0, f"{W[version]['file']}, clause C4"
    cap = W[version]["consumables_cap"]["value"]
    return (amount if cap is None else min(amount, cap)), W[version]["consumables_cap"]["source"]


def zd_claim_rank(policy_no: str, claim_no: str) -> int:
    """Clause N3: position of this claim among non-rejected claims on the policy, by intimation order."""
    rows = db.rows("SELECT claim_no, status FROM claims WHERE policy_no = ? ORDER BY intimation_date, claim_no",
                   (policy_no,))
    counted = [r["claim_no"] for r in rows if r["status"] != "rejected" or r["claim_no"] == claim_no]
    return counted.index(claim_no) + 1


def _rupees(x) -> int:
    return int(Decimal(str(x)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def calculate_payable(claim_no: str) -> dict:
    claim = db.one("SELECT * FROM claims WHERE claim_no = ?", (claim_no,))
    if not claim:
        raise LookupError(f"No claim {claim_no} in LaneSure's records.")
    pol = db.one("SELECT * FROM policies WHERE policy_no = ?", (claim["policy_no"],))
    items = db.rows("SELECT * FROM claim_items WHERE claim_no = ? ORDER BY item_id", (claim_no,))
    trace: list[str] = []
    v = resolve_policy_version(pol["start_date"])
    wfile = W[v]["file"]
    trace.append(f"policy {pol['policy_no']} started {pol['start_date']} -> wording {v} ({W[v]['applies']['source']})")
    if pol["wording_version"] and pol["wording_version"] != v:
        trace.append(f"note: policy record says {pol['wording_version']}, but clause A1/A2 gives {v}; using {v}")
    addons = {a.strip().upper() for a in (pol["addons"] or "").split(",") if a.strip()}
    months = completed_months(dt.date.fromisoformat(pol["registration_date"]), dt.date.fromisoformat(claim["loss_date"]))
    trace.append(f"vehicle age {months} completed months (first registered {pol['registration_date']}, loss {claim['loss_date']})")
    sources = [f"{wfile}, clause C8", f"{wfile}, Schedule A", f"{wfile}, Schedule B"]

    zd_applies = False
    if "ZD" in addons:
        rank = zd_claim_rank(pol["policy_no"], claim_no)
        zd_applies = rank <= ZD["max_claims_per_policy_year"]
        trace.append(f"Nil Depreciation on policy; this is claim #{rank} in the policy year -> "
                     + ("depreciation waived except tyres, tubes, batteries" if zd_applies
                        else "third or later claim, Schedule A applies in full") + f" ({ZD['count_source']})")
        sources += [ZD["source"], ZD["count_source"]] + ([ZD["exempt_source"]] if zd_applies else [])

    parts = dep = labour = cons = 0
    lines = []
    for it in items:
        labour += it["labour_cost"] or 0
        mat = (it["material"] or "").lower()
        if mat == "consumable" or it["category"] == "consumable":
            cons += it["part_cost"] or 0
            lines.append({"part": it["part_name"], "consumable": it["part_cost"], "labour": it["labour_cost"]})
            continue
        cost = it["part_cost"] or 0
        rate = part_rate(v, mat, months)
        if zd_applies and mat not in ZD["exempt_materials"]:
            rate = 0
        d = cost * rate / 100
        parts += cost
        dep += d
        lines.append({"part": it["part_name"], "material": mat, "cost": cost, "dep_rate": rate, "dep": d,
                      "labour": it["labour_cost"]})
    cons_paid, cons_src = consumables_payable(v, "CON" in addons, cons)
    if cons:
        sources.append(cons_src)
    cd = compulsory_deductible(v, pol["engine_cc"])
    vd = pol["voluntary_deductible"] or 0
    estimate = parts + cons + labour
    threshold = W[v]["total_loss_threshold_pct"]["value"] / 100 * pol["idv"]
    result = {"claim_no": claim_no, "policy_no": pol["policy_no"], "wording_version": v, "vehicle_age_months": months,
              "addons": sorted(addons), "items": lines, "parts": parts, "depreciation": _rupees(dep), "labour": labour,
              "consumables": cons, "consumables_paid": cons_paid, "compulsory_deductible": cd,
              "voluntary_deductible": vd, "estimate_before_depreciation": estimate, "idv": pol["idv"],
              "zd_applies": zd_applies}
    if estimate > threshold:
        payable = max(0, pol["idv"] - cd - vd)
        trace.append(f"repair estimate {estimate} > 75% of IDV {pol['idv']} ({threshold:.0f}) -> constructive total loss "
                     f"({W[v]['total_loss_threshold_pct']['source']})")
        trace.append(f"payable = IDV {pol['idv']} - compulsory deductible {cd} - voluntary deductible {vd} = {payable}")
        sources = [W[v]["total_loss_threshold_pct"]["source"], f"{wfile}, Schedule B"]
        result.update(total_loss=True, payable=payable)
    else:
        payable = max(0, _rupees(parts - dep + labour + cons_paid - cd - vd))
        trace.append(f"parts {parts} - depreciation {_rupees(dep)} + labour {labour} + consumables paid {cons_paid}"
                     f" (of {cons}) - compulsory deductible {cd} - voluntary deductible {vd} = {payable}")
        result.update(total_loss=False, payable=payable)
    result["trace"] = trace
    result["sources"] = list(dict.fromkeys(sources + ["database: claims, claim_items, policies"]))
    return result


def hypothetical_consumables(start_date: dt.date, consumables: int) -> dict:
    """'A policy that started on <date> has the Consumables add-on; consumables cost Rs X; how much is paid?'"""
    v = resolve_policy_version(start_date)
    paid, src = consumables_payable(v, True, consumables)
    cap = W[v]["consumables_cap"]["value"]
    trace = [f"policy starting {start_date:%d %B %Y} -> wording {v} ({W[v]['applies']['source']})",
             f"consumables {consumables}; cap {'none (paid in full)' if cap is None else cap} -> paid {paid}"]
    return {"wording_version": v, "consumables": consumables, "cap": cap, "payable": paid, "trace": trace,
            "sources": [src, W[v]["applies"]["source"], RATES["addons"]["CON"]["cap_rule_source"]]}
