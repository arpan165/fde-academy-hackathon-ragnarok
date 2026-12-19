"""Rules read from the in-force documents, applied in code (no numbers are hard-coded here).

- relief_for / check_intimation   relief circulars ("losses between A and B in <cities> ... intimated within N days")
- approval_override_for           circulars/memos that vary approval limits for a region, cause and intimation window
- grievance_deadline              complaint date from a recorded call or DB grievance + grievance policy resolution days
- labour_rate                     rate-card row (formulas evaluated at ingest) for the garage's city tier
Every result carries the citations it used.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

from app.core import db
from app.core.auth import AuthContext
from app.core.calculator import resolve_policy_version
from app.core.config import TODAY
from app.core.fmt import inr
from app.core.rates import RATES
from app.core.tools.base import NotFound, ToolResult
from app.core.tools.claims import _check_claim_access
from app.rag.ingest import CITIES, REGIONS, dates_in, region_of
from app.rag.retrieval import get_hybrid

AMOUNT = r"(?:₹|Rs\.?\s?)\s?([\d,]+)"


def _amt(s: str) -> int:
    return int(s.replace(",", ""))


def _d(s: str | None) -> dt.date | None:
    return dt.date.fromisoformat(s) if s else None


def _docs(roles=("circular", "regional_memo")) -> dict[str, list]:
    """In-force circular/memo chunks grouped by file, in paragraph order."""
    out: dict[str, list] = {}
    for c in get_hybrid().chunks:
        m = c.metadata
        if m.document_role in roles and m.status == "in_force" and m.extraction_confidence not in ("low", "none"):
            out.setdefault(m.source_file, []).append(c)
    return out


def _cause_matches(text: str, cause: str | None) -> bool:
    if not cause:
        return True
    flood = bool(re.search(r"flood|heavy rainfall|waterlogg|inundation", text, re.I))
    return flood if cause.startswith("flood") else not flood or "collision" in text.lower()


# ---------------------------------------------------------------- relief circulars (intimation)
@dataclass
class Relief:
    days: int
    window: tuple[dt.date, dt.date]
    cities: list[str]
    citation: str
    scope_citation: str


def relief_for(loss_date: dt.date, city: str, cause: str | None) -> Relief | None:
    best = None
    for file, chunks in _docs(("circular",)).items():
        text = " ".join(re.sub(r"\s+", " ", c.text) for c in chunks)
        days = re.search(r"intimated within (\d+) days of the loss is treated as intimated on time", text)
        win = re.search(r"losses?\b[^.]{0,80}?between (\d{1,2} [A-Z][a-z]+ 20\d{2}) and (\d{1,2} [A-Z][a-z]+ 20\d{2})", text)
        if not (days and win):
            continue
        a, b = (dt.date.fromisoformat(x) for x in (dates_in(win.group(1))[0], dates_in(win.group(2))[0]))
        scope = text[win.start() - 200: win.end() + 120]
        cities = [c for c in CITIES if re.search(rf"\b{c}\b", scope)]
        if not (a <= loss_date <= b and city in cities and _cause_matches(scope, cause)):
            continue
        cite = next((c.citation for c in chunks if "intimated within" in c.text), chunks[0].citation)
        scope_cite = next((c.citation for c in chunks if "between" in c.text), chunks[0].citation)
        r = Relief(int(days.group(1)), (a, b), cities, cite, scope_cite)
        best = r if not best or r.days > best.days else best
    return best


def check_intimation(ctx: AuthContext, claim_no: str) -> ToolResult:
    _check_claim_access(ctx, claim_no)
    row = db.one("SELECT c.loss_date, c.intimation_date, c.loss_city, c.cause, c.status, p.start_date FROM claims c "
                 "JOIN policies p ON p.policy_no = c.policy_no WHERE c.claim_no = ?", (claim_no,))
    if not row:
        raise NotFound(f"No claim {claim_no} in LaneSure's records.")
    loss, intim = _d(row["loss_date"]), _d(row["intimation_date"])
    v = resolve_policy_version(row["start_date"])
    limit = RATES["wordings"][v]["intimation_limit"]
    delay_days = (intim - loss).days
    trace = [f"loss {loss}, intimated {intim}: {delay_days} days later; policy follows wording {v}: {limit['value']} ({limit['source']})"]
    m = re.match(r"(\d+) (hours|days)", limit["value"])
    allowed_days = int(m.group(1)) / (24 if m.group(2) == "hours" else 1)
    sources = [limit["source"], "database: claims, policies"]
    relief = relief_for(loss, row["loss_city"], row["cause"])
    if relief:
        allowed_days = max(allowed_days, relief.days)
        trace.append(f"relief circular applies ({row['loss_city']}, {row['cause']}, loss between {relief.window[0]} and "
                     f"{relief.window[1]}): within {relief.days} days ({relief.citation})")
        sources = [relief.citation, relief.scope_citation] + sources
    on_time = delay_days <= allowed_days
    return ToolResult(data={"claim_no": claim_no, "delay_days": delay_days, "allowed_days": allowed_days,
                            "wording_limit": limit["value"], "relief_days": relief.days if relief else None,
                            "on_time": on_time, "city": row["loss_city"], "cause": row["cause"]},
                      trace=trace, sources=list(dict.fromkeys(sources)), value="yes" if on_time else "no")


# ---------------------------------------------------------------- approval limits varied by circular / memo
@dataclass
class ApprovalOverride:
    exec_limit: int
    manager_limit: int | None
    region: str
    citations: list[str] = field(default_factory=list)
    note: str = ""


def approval_override_for(region: str | None, cause: str | None, intimation: dt.date | None,
                          approval_date: dt.date = TODAY) -> ApprovalOverride | None:
    if not region:
        return None
    best = None
    for file, chunks in _docs().items():
        text = " ".join(re.sub(r"\s+", " ", c.text) for c in chunks)
        lim = re.search(r"Claims Executive (?:may )?approves? a payable amount up to " + AMOUNT, text)
        if not lim:
            continue
        doc_region = next((r for r in REGIONS if r.lower() in text.lower()), None)
        if doc_region != region:  # manual 2.6: a regional instruction applies only in its region
            continue
        if not _cause_matches(text, cause):
            continue
        w = re.search(r"intimated on or after (\d{1,2} [A-Z][a-z]+ 20\d{2})(?: and before (\d{1,2} [A-Z][a-z]+ 20\d{2}))?", text)
        if w and intimation:
            start = dt.date.fromisoformat(dates_in(w.group(1))[0])
            end = dt.date.fromisoformat(dates_in(w.group(2))[0]) if w.group(2) else None
            if intimation < start or (end and intimation >= end):
                continue
        issued = _d(chunks[0].metadata.issued_date)
        if issued and approval_date < issued:
            continue
        mgr = re.search(r"up to " + AMOUNT + r" is approved by a Claims Manager", text)
        cite_lim = next((c.citation for c in chunks if re.search(r"approves? a payable amount", c.text)), chunks[0].citation)
        cite_scope = next((c.citation for c in chunks if "applies" in c.text and c.citation != cite_lim), None)
        o = ApprovalOverride(_amt(lim.group(1)), _amt(mgr.group(1)) if mgr else None, region,
                             [x for x in (cite_lim, cite_scope) if x], (issued or dt.date.min).isoformat())
        if not best or o.note > best.note:
            best = o  # the later document prevails (manual 2.3); note holds its issue date
    return best


def hypothetical_approver(question: str, amount: int, intimation: dt.date | None) -> ToolResult:
    """'A flood claim handled by the Pune desk, intimated on 5 Dec, payable Rs 1,80,000: who approves?'"""
    ql = question.lower()
    city = next((c for c in CITIES if re.search(rf"\b{c.lower()}\b", ql)), None)
    region = region_of(city) if city else next((r for r in REGIONS if r.lower() in ql), None)
    cause = "flood" if re.search(r"flood|heavy rain|waterlog", ql) else ("collision" if "collision" in ql else None)
    limits = RATES["approval_limits"]
    exec_limit, mgr_limit = limits["claims_executive"]["value"], limits["claims_manager"]["value"]
    sources, trace = [limits["claims_executive"]["source"]], []
    o = approval_override_for(region, cause, intimation)
    if o:
        exec_limit, mgr_limit = o.exec_limit, o.manager_limit or mgr_limit
        sources = o.citations + sources
        trace.append(f"{o.citations[0]} sets executive up to {exec_limit}, manager up to {mgr_limit} for {cause} claims in {region}")
    else:
        trace.append(f"no circular or memo varies the limits for {cause or 'this'} claims in {region or 'this place'}: SOP section 5")
    role = ("Claims Executive" if amount <= exec_limit else "Claims Manager" if amount <= mgr_limit else "Head of Claims")
    return ToolResult(data={"amount": amount, "role": role, "exec_limit": exec_limit, "mgr_limit": mgr_limit,
                            "region": region, "city": city, "cause": cause, "override": bool(o)},
                      trace=trace, sources=sources, value=role)


# ---------------------------------------------------------------- complaints
MONTHS = "January February March April May June July August September October November December".split()
SPOKEN_DATE = re.compile(r"(?:(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),? )?(?:the )?(\d{1,2})(?:st|nd|rd|th)? of (" + "|".join(MONTHS) + r")(?:,? (20\d{2}))?", re.I)


def grievance_deadline(ctx: AuthContext, claim_no: str) -> ToolResult:
    _check_claim_access(ctx, claim_no)
    sources, trace = [], []
    raised = None
    g = db.one("SELECT raised_on, channel FROM grievances WHERE claim_no = ? ORDER BY raised_on DESC", (claim_no,))
    if g:
        raised = _d(g["raised_on"]); sources.append("database: grievances")
        trace.append(f"grievance on record, raised {raised} via {g['channel']}")
    else:
        for c in get_hybrid().chunks:
            m = c.metadata
            if m.document_role in ("call_recording", "transcript") and m.claim_no == claim_no and m.status != "unavailable":
                for sm in SPOKEN_DATE.finditer(c.text):
                    if not re.search(r"complain|grievance|registered", c.text[max(0, sm.start() - 160): sm.end()], re.I):
                        continue
                    day, month, year = int(sm.group(2)), MONTHS.index(sm.group(3).capitalize()) + 1, sm.group(4)
                    years = [int(year)] if year else [TODAY.year, TODAY.year - 1]
                    for y in years:  # a spoken weekday pins the year; otherwise the latest date not after today
                        try:
                            cand = dt.date(y, month, day)
                        except ValueError:
                            continue
                        if sm.group(1) and cand.strftime("%A").lower() != sm.group(1).lower():
                            continue
                        if cand <= TODAY:
                            raised = cand
                            break
                    if raised:
                        sources.append(c.citation)
                        trace.append(f"complaint registered on the call on {raised:%A %d %B %Y} ({c.citation})")
                        break
            if raised:
                break
    if not raised:
        raise NotFound(f"No complaint date for claim {claim_no} can be read from LaneSure's records.")
    rule = next((c for c in get_hybrid().chunks if c.metadata.document_role == "grievance_policy"
                 and re.search(r"resolves? it within (\d+) days", c.text)), None)
    if not rule:
        raise NotFound("The grievance policy's resolution period is not available in LaneSure's records.")
    days = int(re.search(r"resolves? it within (\d+) days", rule.text).group(1))
    due = raised + dt.timedelta(days=days)
    trace.append(f"resolve within {days} days ({rule.citation}) -> {due:%d %B %Y}")
    return ToolResult(data={"claim_no": claim_no, "raised_on": raised.isoformat(), "days": days, "due": due.isoformat()},
                      trace=trace, sources=sources + [rule.citation], value=f"{due.day} {due:%B %Y}")


# ---------------------------------------------------------------- labour rates
def labour_rate(ctx: AuthContext, garage_id: str, operation_words: str) -> ToolResult:
    g = db.one("SELECT garage_id, name, city, city_tier FROM garages WHERE garage_id = ?", (garage_id,))
    if not g:
        raise NotFound(f"Garage {garage_id} is not in LaneSure's records.")
    rows = [c for c in get_hybrid().chunks if c.metadata.source_file.startswith("26_Labour_Rate_Card")
            and c.metadata.sheet and c.metadata.status == "in_force" and "Operation =" in c.text]
    q = operation_words.lower()
    best = max(rows, key=lambda c: sum(w in c.text.lower() for w in re.findall(r"[a-z]{4,}", q)), default=None)
    if not best:
        raise NotFound("The labour rate card is not available in LaneSure's records.")
    tier = int(g["city_tier"])
    m = re.search(rf"Tier {tier} \(₹\) = ([\d.]+)", best.text)
    op = re.search(r"Operation = ([^;]+); Unit = ([^;]+)", best.text)
    if not m:
        raise NotFound(f"No tier {tier} rate for {op.group(1) if op else 'that operation'} in the rate card.")
    rate = int(float(m.group(1)))
    mult = next((c for c in get_hybrid().chunks if c.metadata.sheet == "Multipliers" and f"Tier {tier}" in c.text), None)
    trace = [f"{garage_id} {g['name']} is in {g['city']}, city tier {tier} (database: garages)",
             f"{op.group(1) if op else ''} {op.group(2) if op else ''}: tier {tier} rate {rate} ({best.citation})"]
    return ToolResult(data={"garage": garage_id, "city": g["city"], "tier": tier, "rate": rate,
                            "operation": op.group(1) if op else None, "unit": op.group(2) if op else None},
                      trace=trace, sources=[best.citation] + ([mult.citation] if mult else []) + ["database: garages"],
                      value=rate)


__all__ = ["check_intimation", "approval_override_for", "grievance_deadline", "labour_rate", "relief_for", "inr"]
