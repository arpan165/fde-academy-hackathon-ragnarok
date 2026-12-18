import datetime as dt

import pytest

from app.core.auth import build_context
from app.core.tools.base import AccessDenied
from app.core.tools.claims import get_claim, search_claims
from app.core.tools.garages import get_garage_status

EXEC = build_context("ST-003", "claims_executive")
MGR = build_context("ST-030", "claims_manager")


def test_counts():
    assert search_claims(EXEC, status="referred").value == 70
    assert search_claims(MGR, status="settled", loss_city="Pune").value == 78


def test_customer_sees_only_own_claims():
    cust = build_context("CU-11738", "customer")
    with pytest.raises(AccessDenied):
        get_claim(cust, "CL-26-0003700")
    with pytest.raises(AccessDenied):  # same answer for a claim that does not exist: no probing
        get_claim(cust, "CL-26-9999999")
    r = get_claim(cust, "CL-26-0001184")
    assert r.value == "settled"
    assert "XXXX" not in r.data["policyholder"]["phone"]  # a customer sees their own phone in full


def test_customer_search_is_scoped():
    cust = build_context("CU-10625", "customer")
    assert search_claims(cust).value == len(cust.own_claim_ids) > 0


def test_exec_phone_masked_and_no_fraud_flag():
    r = get_claim(EXEC, "CL-26-0004577")
    assert "48483" not in r.data["policyholder"]["phone"] and r.data["policyholder"]["phone"].endswith("8483")
    assert "fraud_flag" not in r.data["claim"]
    assert "fraud_flag" in get_claim(MGR, "CL-26-0004577").data["claim"]


def test_filters_allowlisted():
    with pytest.raises(ValueError):
        search_claims(EXEC, **{"status; DROP TABLE claims": "x"})


def test_garage_status():
    assert get_garage_status(EXEC, "G-114").value == "no"
    assert get_garage_status(EXEC, "G-131").value == "yes"
    assert get_garage_status(EXEC, "G-185", dt.date(2026, 8, 20)).value == "no"
    assert get_garage_status(EXEC, "G-185").value == "yes"
    assert get_garage_status(EXEC, "G-220", dt.date(2026, 6, 10)).value == "no"  # corrected to 15 June
    assert any("bulletin_2026-11-16" in s for s in get_garage_status(EXEC, "G-114").sources)
    assert any("bulletin_2026-12-07" in s for s in get_garage_status(EXEC, "G-131").sources)


def test_approver():
    from app.core.fmt import inr
    from app.core.tools.approver import get_approver
    assert get_approver(EXEC, "CL-26-0002235").value == "Claims Executive"  # B3: 54,400 on record
    assert get_approver(EXEC, "CL-26-0002389").value == "Head of Claims"    # total loss, SOP section 5
    assert any("Claims_Desk_SOP" in s and "section 5" in s for s in get_approver(EXEC, "CL-26-0002235").sources)
    assert inr(274000) == "₹2,74,000" and inr(35970) == "₹35,970" and inr(150000) == "₹1,50,000"
