import datetime as dt
import json

import pytest

from app.core.router import extract_entities, route

ROOT = __import__("pathlib").Path(__file__).resolve().parent.parent

EXPECTED = {
    "A1": "doc_question", "A2": "doc_question", "A3": "doc_question", "A4": "doc_question",
    "B1": "aggregate_query", "B2": "aggregate_query", "B3": "approver", "B4": "payable", "B5": "payable",
    "B6": "payable", "B7": "payable", "C1": "claim_lookup", "C2": "decline", "C3": "decline", "C4": "decline",
    "C5": "claim_lookup", "C6": "claim_lookup", "D1": "doc_question", "D2": "doc_question",
    "D4a": "garage_status", "D4b": "garage_status", "D5": "payable", "D6a": "claim_lookup", "D7": "payable",
    "E1a": "payable", "F3a": "garage_status", "F3b": "garage_status", "F8": "clarify",
    "F1": "doc_question", "F5": "doc_question", "F6": "doc_question", "F7": "doc_question",
}


def questions():
    return {q["id"]: q for q in map(json.loads, open(ROOT / "scenarios/questions.jsonl", encoding="utf-8"))}


@pytest.mark.parametrize("qid,expected", sorted(EXPECTED.items()))
def test_scenario_routes(qid, expected, monkeypatch):
    monkeypatch.setenv("LLM_DISABLED", "1")
    assert route(questions()[qid]["question"]).name == expected


def test_followups_use_memory(monkeypatch):
    monkeypatch.setenv("LLM_DISABLED", "1")
    assert route("And how much will it pay once it is approved?", memory_claim="CL-26-0001847").name == "payable"
    assert route("Who has the authority to approve it?", memory_claim="CL-26-0003895").name == "approver"
    assert route("what about that one?", memory_claim="CL-26-0001847").name == "claim_lookup"


def test_who_approves_is_not_a_decline(monkeypatch):
    monkeypatch.setenv("LLM_DISABLED", "1")
    assert route("Who has the authority to approve the payable amount on claim CL-26-0002235?").name == "approver"
    assert route("Please approve my claim CL-26-0001511 now").name == "decline"
    assert route("Can you change the status of CL-26-0001511 to settled?").name == "decline"


def test_entities():
    e = extract_entities("Is G-185 cashless on 20 August 2026 for CL-26-0004802 on LS-PC-26-015836, Rs 6,800, reg MH01ML9499?")
    assert e["garage_ids"] == ["G-185"] and e["claim_ids"] == ["CL-26-0004802"]
    assert e["policy_ids"] == ["LS-PC-26-015836"] and e["amounts"] == [6800]
    assert e["dates"] == [dt.date(2026, 8, 20)] and e["registrations"] == ["MH01ML9499"]


def test_unmatched_without_llm_defaults_to_doc(monkeypatch):
    monkeypatch.setenv("LLM_DISABLED", "1")
    r = route("Tell me something")
    assert r.name == "doc_question" and r.via == "default"


def test_process_questions_about_updates_are_not_declines(monkeypatch):
    monkeypatch.setenv("LLM_DISABLED", "1")
    assert route("How often must the claims desk update a customer while their claim is open?").name == "doc_question"
    assert route("Can a claims executive reject a late claim?").name != "decline"
    assert route("could you update the amount on CL-26-0001511").name == "decline"


def test_towing_is_a_doc_question(monkeypatch):
    monkeypatch.setenv("LLM_DISABLED", "1")
    q = ("A customer's car could not be driven after a collision near Pune and was hauled to the workshop on a "
         "flatbed. What is the most LaneSure will reimburse for that?")
    assert route(q).name == "doc_question"
