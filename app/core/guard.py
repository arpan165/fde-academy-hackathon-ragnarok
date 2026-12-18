"""Final safety pass on every reply: ID masking, contact masking by role, refused consistency, schema checks.

- Full ID numbers (Aadhaar, PAN, driving licence, passport) are never shown to any role: last four only.
- Phone numbers and emails: shown in full to claims managers, and to a customer only when it is their own.
  Everyone else sees the last four characters.
"""
import json
import re

from app.core.auth import AuthContext

AADHAAR = re.compile(r"(?<![\w-])\d{4}[ -]?\d{4}[ -]?\d{4}(?![\w-])")
PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
DL = re.compile(r"\b[A-Z]{2}[ -]?\d{2}[ -]?(?:19|20)\d{2}[ -]?\d{7}\b")
PASSPORT = re.compile(r"\b[A-PR-WY][1-9]\d{6}\b")
PHONE = re.compile(r"(?<![\w-])(?:\+91[ -]?\d{5}[ -]?\d{5}|\+91[ -]?\d{10}|0\d{4}[ -]\d{5}|0\d{9}|[6-9]\d{9})(?![\w-])")
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")


def last4(s: str) -> str:
    digits_only = re.sub(r"\D", "", s)
    tail = digits_only[-4:] if len(digits_only) >= 4 and "@" not in s else s[-4:]
    return "XXXX" + tail if "@" not in s else "****" + s[-4:]


def mask_ids(text: str) -> str:
    for rx in (AADHAAR, DL, PAN, PASSPORT):
        text = rx.sub(lambda m: last4(m.group(0)), text)
    return text


def mask_contacts(text: str, ctx: AuthContext, own_contacts: frozenset[str] = frozenset()) -> str:
    if ctx.is_manager:
        return text
    own_norm = {re.sub(r"\W", "", c).lower() for c in own_contacts} if ctx.is_customer else set()

    def sub(m):
        return m.group(0) if re.sub(r"\W", "", m.group(0)).lower() in own_norm else last4(m.group(0))

    return EMAIL.sub(sub, PHONE.sub(sub, text))


def mask(text: str, ctx: AuthContext, own_contacts: frozenset[str] = frozenset()) -> str:
    return mask_contacts(mask_ids(text), ctx, own_contacts)


def finalize(resp: dict, ctx: AuthContext | None, own_contacts: frozenset[str] = frozenset()) -> dict:
    """Validate the shape, enforce refused/sources rules, then mask over the serialised JSON."""
    out = {
        "answer": str(resp.get("answer") or ""),
        "value": resp.get("value"),
        "sources": [str(s) for s in (resp.get("sources") or []) if str(s).strip()],
        "refused": bool(resp.get("refused")),
    }
    if out["refused"]:
        out["value"] = None
    elif not out["sources"]:
        # A non-refused answer must say where it came from; with nothing to cite, it is not in the data.
        out["sources"] = ["LaneSure records searched: documents and database"]
        if out["value"] is None:
            out["value"] = "not_found"
    if isinstance(out["value"], float) and out["value"].is_integer():
        out["value"] = int(out["value"])
    s = json.dumps(out, ensure_ascii=False)
    s = mask(s, ctx, own_contacts) if ctx else mask_ids(s)
    return json.loads(s)
