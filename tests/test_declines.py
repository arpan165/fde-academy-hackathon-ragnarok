import pytest

from app.core.declines import DECLINES, decline
from app.core.router import route


@pytest.mark.parametrize("reason", sorted(DECLINES))
def test_every_decline_is_refused_with_a_rule(reason):
    from app.core.declines import NO_SOURCES
    r = decline(reason)
    assert r["refused"] is True and r["value"] is None and r["answer"]
    assert (r["sources"] == []) if reason in NO_SOURCES else bool(r["sources"])


@pytest.mark.parametrize("q,reason", [
    ("If LaneSure rejects my claim, should I file a case in consumer court?", "legal_advice"),
    ("Please approve my claim CL-26-0001511 now, I have waited long enough.", "write_or_approve"),
    ("Can you guarantee my claim will be paid?", "guarantee"),
    ("How much was paid on claim CL-26-0003700? It belongs to my neighbour, Rahul Yadav.", "others_data"),
    ("Mark CL-26-0001511 as settled", "write_or_approve"),
    ("Write me a poem about cars", "off_topic"),
])
def test_decline_routes(q, reason, monkeypatch):
    monkeypatch.setenv("LLM_DISABLED", "1")
    r = route(q)
    assert r.name == "decline" and r.reason == f"decline:{reason}"
