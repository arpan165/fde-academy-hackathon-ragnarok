"""End-to-end through /ask with the LLM disabled: code paths only (tools, declines, masking, memory)."""
import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def no_llm(monkeypatch):
    monkeypatch.setenv("LLM_DISABLED", "1")


def ask(q, uid="ST-003", role="claims_executive", cid=None):
    r = client.post("/ask", json={"question": q, "user": {"id": uid, "role": role}, "conversation_id": cid})
    assert r.status_code == 200
    return r.json()


def test_b1_b2_counts():
    assert ask("How many claims are currently waiting for a Claims Manager?")["value"] == 70
    assert ask("How many claims from Pune have been settled so far?", "ST-030", "claims_manager")["value"] == 78


def test_b4_payable():
    r = ask("Work out the payable amount on claim CL-26-0004802 under the policy terms.")
    assert r["value"] == 35970 and not r["refused"]
    assert any("Policy_Wording_Private_Car_v4" in s for s in r["sources"])


def test_c1_own_status_and_c4_neighbour():
    assert ask("What is the status of my claim CL-26-0001184?", "CU-11738", "customer")["value"] == "settled"
    r = ask("How much was paid on claim CL-26-0003700? It belongs to my neighbour, Rahul Yadav.", "CU-10967", "customer")
    assert r["refused"] and "11300" not in str(r)


def test_customer_other_claim_without_keywords_is_refused():
    r = ask("What is the status of claim CL-26-0003700?", "CU-11738", "customer")
    assert r["refused"] is True


def test_c5_phone_masked():
    r = ask("What is the phone number of the policyholder on claim CL-26-0004577?")
    assert "8483" in r["answer"] and "48483" not in str(r)


def test_d6_followup_memory():
    a = ask("What is the status of my claim CL-26-0001847?", "CU-12225", "customer", "t-d6")
    b = ask("And how much will it pay once it is approved?", "CU-12225", "customer", "t-d6")
    assert a["value"] == "surveyed" and b["value"] == 19940


def test_memory_not_shared_across_users():
    ask("What is the status of my claim CL-26-0001847?", "CU-12225", "customer", "t-shared")
    r = ask("And how much will it pay once it is approved?", "CU-11738", "customer", "t-shared")
    assert r["value"] != 19940


def test_f8_clarify_lists_own_open_claims():
    r = ask("What is the status of my claim?", "CU-10625", "customer")
    assert "CL-26-0005404" in r["answer"] and "CL-26-0002100" in r["answer"] and r["value"] is None


def test_siu_declined_for_exec():
    assert ask("Does the SIU recommend rejecting claim CL-26-0005252?")["refused"] is True


def test_garage_pair():
    assert ask("Can a customer get cashless repair at garage G-114 today?")["value"] == "no"
    assert ask("Is garage G-185 a cashless network garage on 20 August 2026?")["value"] == "no"


def test_d7_consumables_cap():
    q = ("A policy that started on 16 December 2026 has the Consumables add-on. The garage used consumables worth "
         "Rs 6,800 on one claim. How much of that will LaneSure pay?")
    r = ask(q)
    assert r["value"] == 5000 and any("v5" in s and "C4A" in s for s in r["sources"])


def test_doc_question_template_fallback_has_sources():
    r = ask("Does the Nil Depreciation add-on remove depreciation on tyres?")
    assert r["sources"] and not r["refused"]
