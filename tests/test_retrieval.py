import pytest

from app.core.auth import build_context
from app.core.retrieval import get_retriever, tokenize

EXEC = build_context("ST-003", "claims_executive")

# (question, filters, file fragment, clause label) -> the deciding clause must be in the top 5
RECALL = [
    ("how soon after a loss must an own-damage claim be intimated", {"version": "v5"}, "Private_Car_v5", "clause F1"),
    ("Does the Nil Depreciation add-on remove depreciation on tyres?", {}, "Addon_Covers", "clause N2"),
    ("What depreciation applies to a fibreglass rear spoiler that is replaced?", {"version": "v5"}, "Private_Car_v5", "Schedule A"),
    ("How many days do I have to report a claim?", {"version": "v3"}, "Private_Car_v3", "clause F1"),
    ("I have lost my RC book. What can I give LaneSure instead?", {}, "Motor_Claims_Manual", "section 3.4"),
    ("How often must the claims desk update a customer while their claim is open?", {}, "04_Claims_Desk_SOP", "section 6"),
    ("towing reimbursement limit outside a Metro City flatbed", {}, "Motor_Claims_Manual", "endorsement E-07"),
    ("No Claim Bonus after a claim drops by one slab", {"version": "v4"}, "Private_Car_v4", "clause G2"),
]


@pytest.mark.parametrize("q,filters,file,clause", RECALL)
def test_recall_at_5(q, filters, file, clause):
    hits = get_retriever().search(q, EXEC, filters, k=5)
    assert any(file in h.file and (h.clause_id or "").endswith(clause) for h in hits), [h.citation for h in hits]


def test_excluded_sources_never_returned():
    for q in ("hours before a planned hospitalisation must the insurer be told", "wording version 6 effective"):
        for h in get_retriever().search(q, EXEC, {}, k=10):
            assert h.status not in ("archive", "draft", "other_insurer"), h.citation


def test_version_filter_only_touches_wordings():
    hits = get_retriever().search("depreciation plastic parts", EXEC, {"version": "v3"}, k=10)
    assert all(h.version in (None, "v3") for h in hits)


def test_tokenize_plurals():
    assert tokenize("depreciated") == tokenize("depreciation") and tokenize("Tyres") == tokenize("tyre")
