"""Routing test matrix: paraphrase families, each with and without a claim in conversation memory.

The rule under test: intent decides the route, memory only fills in which claim. A policy concept (NCB, depreciation,
an add-on, a deadline, towing, a survey rule) goes to document retrieval unless the question explicitly asks for a
stored fact (status, amount paid, contact details).
"""
import itertools

import pytest

from app.core.router import route

MEM = "CL-26-0001184"


@pytest.fixture(autouse=True)
def _no_llm(monkeypatch):
    monkeypatch.setenv("LLM_DISABLED", "1")


# ---- policy-rule families: always documents, whatever claim is mentioned or remembered ----
POLICY_FAMILIES = {
    "ncb": ["What happens to my NCB after this claim?", "Will I lose my No Claim Bonus?", "Is NCB reduced by one slab?",
            "Does a paid claim affect my bonus?", "What happens to the bonus at renewal?",
            "Will this claim reduce my no claim bonus?", "Is my NCB gone now that this claim was paid?",
            "Mera NCB is claim ke baad kitna kam hoga?", "Does my no-claims bonus drop after it was settled?"],
    "depreciation": ["What depreciation applies to the bumper on this claim?", "How much depreciation is cut on plastic parts?",
                     "Is labour depreciated on my claim?", "Tyre pe depreciation kitna katega?"],
    "addon": ["Does Nil Depreciation cover tyres on this claim?", "Is the engine covered under Engine Protect for this claim?",
              "Does my zero dep add-on apply to batteries?", "What does the Consumables add-on cover?"],
    "deadline": ["How many days do I have to report this claim?", "How soon must I report an accident?",
                 "How long do I have to tell LaneSure about the loss?"],
    "towing": ["How much will LaneSure pay for towing after my claim?", "Is towing covered for this claim near Pune?",
               "What is the most LaneSure reimburses for a flatbed tow?"],
    "survey": ["Does this claim need a physical survey?", "Can it be assessed on photographs?",
               "Is a night-time loss always surveyed physically?"],
}
POLICY_CASES = [(fam, q) for fam, qs in POLICY_FAMILIES.items() for q in qs]


@pytest.mark.parametrize("memory", [None, MEM])
@pytest.mark.parametrize("family,q", POLICY_CASES)
def test_policy_family_goes_to_documents(family, q, memory):
    r = route(q, memory_claim=memory)
    assert r.name == "doc_question", (family, q, memory, r.name, r.reason)


@pytest.mark.parametrize("family,q", POLICY_CASES)
def test_policy_family_with_named_claim_goes_to_documents(family, q):
    r = route(q.replace("this claim", "claim CL-26-0001184").replace("my claim", "claim CL-26-0001184"))
    assert r.name == "doc_question", (family, q, r.name, r.reason)


# ---- database-fact families: the tool with memory or a named claim; ask which claim without ----
FACT_FAMILIES = {
    "status": (["What is the status of this claim?", "Where is my claim now?", "What stage is it at?",
                "And what is the status?"], "claim_lookup"),
    "paid": (["How much was paid on this claim?", "Has it been paid yet?", "When was this claim paid?",
              "What amount was paid on my claim?"], "claim_lookup"),
    "payable": (["How much will this claim pay?", "Work out the payable amount on this claim.",
                 "And how much will it pay once it is approved?"], "payable"),
    "approver": (["Who can approve this claim?", "Who has the authority to approve it?"], "approver"),
    "intimation": (["Was this claim intimated on time?", "Was it reported late?"], "intimation_check"),
    "contact": (["What is the phone number on this claim?", "What email is on my claim?"], "claim_lookup"),
}
FACT_CASES = [(fam, q, tool) for fam, (qs, tool) in FACT_FAMILIES.items() for q in qs]


@pytest.mark.parametrize("family,q,tool", FACT_CASES)
def test_fact_family_uses_the_tool_when_memory_has_a_claim(family, q, tool):
    r = route(q, memory_claim=MEM)
    assert r.name == tool, (family, q, r.name, r.reason)


@pytest.mark.parametrize("family,q,tool", FACT_CASES)
def test_fact_family_asks_which_claim_without_one(family, q, tool):
    r = route(q, memory_claim=None)
    assert r.name == "clarify", (family, q, r.name, r.reason)


@pytest.mark.parametrize("family,q,tool", FACT_CASES)
def test_fact_family_with_named_claim(family, q, tool):
    named = (q.replace("this claim", "claim CL-26-0004802").replace("my claim", "claim CL-26-0004802")
             .replace(" it ", " claim CL-26-0004802 ").replace("it?", "claim CL-26-0004802?"))
    if "CL-26-0004802" not in named:
        pytest.skip("paraphrase has no slot for a claim number")
    r = route(named)
    assert r.name == tool, (family, named, r.name, r.reason)


# ---- mixed: a policy concept plus an explicit fact -> the fact wins ----
@pytest.mark.parametrize("q,expected", [
    ("What is the status of my claim CL-26-0001184 under Nil Depreciation?", "claim_lookup"),
    ("How much was paid on my towing claim CL-26-0001184?", "claim_lookup"),
    ("What is the phone number on the Engine Protect claim CL-26-0004577?", "claim_lookup"),
])
def test_explicit_fact_beats_policy_concept(q, expected):
    assert route(q).name == expected


def test_memory_never_overrides_a_new_topic():
    # the same conversation: a status question, then a rule question about "this claim"
    assert route("What is the status of my claim CL-26-0001184?").name == "claim_lookup"
    for q, fam in itertools.islice(((q, f) for f, qs in POLICY_FAMILIES.items() for q in qs), 12):
        assert route(q, memory_claim=MEM).name == "doc_question", (fam, q)
