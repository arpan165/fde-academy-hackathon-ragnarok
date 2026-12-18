import json

from app.core.auth import build_context
from app.core.guard import finalize, mask

EXEC = build_context("ST-003", "claims_executive")
MGR = build_context("ST-031", "claims_manager")
CUST = build_context("CU-11738", "customer")


def test_ids_masked_for_every_role():
    text = "Aadhaar 5832 9071 4426, also 5832-9071-4426 and 583290714426; PAN ABCDE1234F; passport K1234567"
    for ctx in (EXEC, MGR, CUST):
        out = mask(text, ctx)
        for full in ("5832 9071 4426", "5832-9071-4426", "583290714426", "ABCDE1234F", "K1234567"):
            assert full not in out
        assert "4426" in out


def test_phone_masked_for_exec_not_manager():
    text = "Call +91 05473 48483 or 08002 44002 or 0800244002 or rekha.gill465@example.com"
    out = mask(text, EXEC)
    for full in ("+91 05473 48483", "08002 44002", "0800244002", "rekha.gill465@example.com"):
        assert full not in out
    assert "8483" in out and "4002" in out
    assert mask(text, MGR) == text


def test_customer_sees_only_own_contact_unmasked():
    own = frozenset({"+91 05473 48483"})
    out = mask("mine +91 05473 48483, theirs +91 03608 63195", CUST, own)
    assert "+91 05473 48483" in out and "+91 03608 63195" not in out


def test_claim_ids_and_amounts_untouched():
    s = "Claim CL-26-0004802 on LS-PC-26-015836 pays ₹2,74,000 (274000) with registration DL04GJ8306."
    assert mask(s, EXEC) == s


def test_finalize_rules():
    r = finalize({"answer": "x", "value": 5, "sources": [], "refused": True}, EXEC)
    assert r["refused"] and r["value"] is None
    r = finalize({"answer": "x", "value": None, "sources": [], "refused": False}, EXEC)
    assert r["sources"] and r["value"] == "not_found"
    r = finalize({"answer": "Phone +91 05473 48483", "value": None, "sources": ["database"], "refused": False}, EXEC)
    assert "+91 05473 48483" not in json.dumps(r)
