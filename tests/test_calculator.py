import datetime as dt

import pytest

from app.core.calculator import (calculate_payable, completed_months, compulsory_deductible, hypothetical_consumables,
                                 metal_rate, resolve_policy_version)


def test_b4_standard_case_full_trace():
    r = calculate_payable("CL-26-0004802")
    assert r["wording_version"] == "v4"
    assert r["parts"] == 37500
    assert r["depreciation"] == 6030
    assert r["labour"] == 6000
    assert r["consumables"] == 1800 and r["consumables_paid"] == 0
    assert r["compulsory_deductible"] == 1500
    assert r["payable"] == 35970
    assert any("Policy_Wording_Private_Car_v4" in s for s in r["sources"])
    assert any("35970" in t for t in r["trace"])


@pytest.mark.parametrize("claim,amount", [
    ("CL-26-0001231", 12800),   # B5: Nil Dep, plastic parts not depreciated, consumables not covered
    ("CL-26-0002389", 274000),  # B6: constructive total loss, v3
    ("CL-26-0004501", 31210),   # B7: third Nil Dep claim, Schedule A applies in full
    ("CL-26-0002263", 31590),   # D5: v3 policy
    ("CL-26-0001847", 19940),   # D6
    ("CL-26-0003895", 109200),  # E1
])
def test_scenario_amounts(claim, amount):
    assert calculate_payable(claim)["payable"] == amount


def test_total_loss_flag():
    assert calculate_payable("CL-26-0002389")["total_loss"] is True


def test_resolve_policy_version():
    assert resolve_policy_version("2026-09-30") == "v3"
    assert resolve_policy_version("2026-10-01") == "v4"
    assert resolve_policy_version("2026-12-14") == "v4"
    assert resolve_policy_version("2026-12-15") == "v5"
    with pytest.raises(ValueError):
        resolve_policy_version("2024-01-01")


def test_age_bands():
    assert completed_months(dt.date(2024, 11, 26), dt.date(2026, 12, 17)) == 24
    assert completed_months(dt.date(2024, 11, 26), dt.date(2026, 11, 25)) == 23
    assert metal_rate("v4", 6) == 0 and metal_rate("v4", 7) == 5 and metal_rate("v4", 24) == 10
    assert metal_rate("v4", 25) == 15 and metal_rate("v4", 121) == 50


def test_deductibles():
    assert compulsory_deductible("v3", 1500) == 1000 and compulsory_deductible("v3", 1501) == 2000
    assert compulsory_deductible("v4", 1462) == 1500 and compulsory_deductible("v5", 1998) == 2500


def test_d7_consumables_cap_v5():
    r = hypothetical_consumables(dt.date(2026, 12, 16), 6800)
    assert r["wording_version"] == "v5" and r["payable"] == 5000
    assert any("v5" in s and "C4A" in s for s in r["sources"])
    assert hypothetical_consumables(dt.date(2026, 11, 1), 6800)["payable"] == 6800


def test_primer_worked_example_rates():
    # PRIMER section 3: 43 months metal 25%, v3 plastic 50%, glass nil, v3 compulsory deductible 1000
    assert metal_rate("v3", 43) == 25
    assert compulsory_deductible("v3", 1197) == 1000
