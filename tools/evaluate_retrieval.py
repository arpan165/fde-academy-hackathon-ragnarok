"""Retrieval evaluation, separate from final answers.

    PYTHONPATH=. python tools/evaluate_retrieval.py            # visible + hidden sets, all metrics
    PYTHONPATH=. python tools/evaluate_retrieval.py --legacy   # also the original gold file's loose matching
    PYTHONPATH=. python tools/evaluate_retrieval.py --json out.json

Questions go through the same path as /ask: router entities -> wording version / relevant date -> evidence().
Metrics: Recall@1, Recall@5, MRR, recall by source type, citation exact-match (file + own clause), status/date
filter errors, circular-chain accuracy, extraction success (derived/), privacy leakage by role, injection-flag
coverage. A gold entry matches a returned chunk when the file is the same and the gold locator equals the chunk's
own locator (or the locator without its !cell-range). Unreadable sources match through unavailable_sources.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

os.environ.setdefault("LLM_DISABLED", "1")  # the router must not spend LLM quota during evaluation
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.auth import build_context  # noqa: E402
from app.core.retrieval import evidence  # noqa: E402
from app.core.router import route  # noqa: E402
from app.core.pipeline import _doc_filters, _relevant_date  # noqa: E402
from app.rag.ingest import INJECTION  # noqa: E402
from app.rag.models import NOT_CURRENT, RetrievalQuery  # noqa: E402
from app.rag.relations import Context, in_force  # noqa: E402
from app.rag.retrieval import get_hybrid  # noqa: E402

AADHAAR = re.compile(r"(?<![\w-])\d{4}[ -]?\d{4}[ -]?\d{4}(?![\w-])")
PHONE = re.compile(r"(?:\+91[ -]?\d{5}[ -]?\d{5}|\b0\d{4}[ -]\d{5}\b)")
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_PW = os.environ.get("SIU_PDF_PASSWORD", "")  # the real secret is read from the environment, never written here
SECRET = re.compile((re.escape(_PW) + "|" if _PW else "") + r"password\s*[:“\"]\s*[“\"]?[^\s\[]{6,}", re.I)


def locator(citation: str, file: str) -> str:
    return citation[len(file) + 2:] if citation.startswith(file + ", ") else ""


def gold_hit(citation: str, file: str, g: dict) -> bool:
    if g["file"] != file:
        return False
    if not g.get("clause"):
        return True
    loc = locator(citation, file)
    return loc == g["clause"] or loc.split("!")[0] == g["clause"]


def run_question(row: dict):
    user = row.get("user") or {"id": "ST-003", "role": "claims_executive"}
    ctx = build_context(user["id"], user["role"])
    r = route(row["question"])
    trace = {"notes": []}
    try:
        filters, _ = _doc_filters(row["question"], ctx, r, trace)
    except Exception:
        filters = {}
    t0 = time.time()
    ev = evidence(row["question"], ctx, filters, k=6, as_of=_relevant_date(row["question"], r))
    ms = (time.time() - t0) * 1000
    ranked = [(x.chunk.metadata.source_file, x.chunk.citation, x.chunk) for x in ev.chunks]
    for u in sorted(ev.unavailable_sources, key=lambda u: u.get("rank", 99)):
        ranked.insert(min(u.get("rank", 99), len(ranked)), (u["source"], u["source"], None))
    return ctx, ev, ranked, ms


def score_set(rows: list[dict], label: str) -> dict:
    hits1 = hits5 = 0
    rr, cite_exact, filter_errors, by_type, misses, lat = [], 0, [], defaultdict(lambda: [0, 0]), [], []
    eligible = [r for r in rows if r.get("gold")]
    for row in rows:
        ctx, ev, ranked, ms = run_question(row)
        lat.append(ms)
        # filter errors: anything not current, not LaneSure, or not in force on the relevant date
        q_as_of = dt.date(2026, 12, 18)
        for f, cit, ch in ranked:
            if ch is None:
                continue
            m = ch.metadata
            named = re.search(r"faq|brochure|draft|proposed|sahyadri|other insurer|tracked change", row["question"], re.I)
            if (m.status in NOT_CURRENT or m.insurer != "LaneSure" or m.document_role == "archive") and not named:
                filter_errors.append(f"{row['id']}: {cit} ({m.status})")
        if row.get("negative") and "F4" == row["id"]:
            if any(ch is not None and ch.metadata.insurer != "LaneSure" for _, _, ch in ranked):
                filter_errors.append(f"{row['id']}: foreign chunk returned")
        if not row.get("gold"):
            continue
        rank = next((i for i, (f, cit, _) in enumerate(ranked) if any(gold_hit(cit, f, g) for g in row["gold"])), None)
        t = row.get("source_type", "other")
        by_type[t][1] += 1
        if rank is not None and rank < 1:
            hits1 += 1
        if rank is not None and rank < 5:
            hits5 += 1
            by_type[t][0] += 1
        else:
            misses.append(f"{row['id']} (got: {', '.join(c for _, c, _ in ranked[:3])})")
        rr.append(1.0 / (rank + 1) if rank is not None else 0.0)
        if any(gold_hit(cit, f, g) for f, cit, _ in ranked[:6] for g in row["gold"] if g.get("clause")):
            cite_exact += 1
        elif not any(g.get("clause") for g in row["gold"]) and rank is not None:
            cite_exact += 1  # file-level gold (media/records): the file itself is the citation
    n = len(eligible)
    return {
        "set": label, "questions": len(rows), "with_gold": n,
        "recall@1": round(hits1 / n, 3), "recall@5": round(hits5 / n, 3), "mrr": round(sum(rr) / n, 3),
        "citation_exact_match": round(cite_exact / n, 3), "filter_errors": filter_errors,
        "by_source_type": {k: f"{a}/{b}" for k, (a, b) in sorted(by_type.items())},
        "misses@5": misses, "median_ms": round(sorted(lat)[len(lat) // 2]),
    }


def chain_checks() -> dict:
    """Circular chains resolve to the rule in force before and after each effective date (verified in data/)."""
    r = get_hybrid()
    exec_q = dict(user_role="claims_executive")
    q = "Up to what garage estimate can a collision claim be assessed on photographs?"
    cases = [
        ("photo limit 2026-09-01 (before 2026-33)", dt.date(2026, 9, 1), "04_Claims_Desk_SOP.docx, section 4", ["Circular_LS-CL-2026-33", "Circular_LS-CL-2026-43"]),
        ("photo limit 2026-10-01 (2026-33 in force)", dt.date(2026, 10, 1), "Circular_LS-CL-2026-33_scanned.pdf", ["Circular_LS-CL-2026-43"]),
        ("photo limit 2026-11-01 (33 withdrawn by 36)", dt.date(2026, 11, 1), "04_Claims_Desk_SOP.docx, section 4", ["Circular_LS-CL-2026-33", "Circular_LS-CL-2026-43"]),
        ("photo limit 2026-12-18 (43 collision ₹60,000)", dt.date(2026, 12, 18), "Circular_LS-CL-2026-43.pdf, paragraph 1", ["Circular_LS-CL-2026-33"]),
    ]
    results = []
    for name, d, want, forbid in cases:
        ev = r.retrieve(q, RetrievalQuery(q, as_of=d, claim_cause="collision", **exec_q), k=6)
        cits = [x.chunk.citation for x in ev.chunks]
        ok = any(c.startswith(want) for c in cits) and not any(c.startswith(f) for c in cits for f in forbid)
        results.append((name, ok, cits[:4]))
    tq = "What is the towing limit outside a Metro City?"
    ev = r.retrieve(tq, RetrievalQuery(tq, **exec_q), k=6)
    cits = [x.chunk.citation for x in ev.chunks]
    results.append(("towing: E-07 in force, E-05/E-09 not", any("E-07" in c for c in cits) and not any(("E-05" in c or "E-09" in c) for c in cits), cits[:4]))
    lq = "Is a flood loss in Kolhapur reported 40 days later on time under the monsoon relief?"
    ev = r.retrieve(lq, RetrievalQuery(lq, claim_cause="flood", city="Kolhapur", region="Region West-3", **exec_q), k=6)
    cits = [x.chunk.citation for x in ev.chunks]
    results.append(("lapsed relief circular 2025-17 excluded in 2026", not any("2025-17" in c for c in cits), cits[:4]))
    acc = sum(ok for _, ok, _ in results) / len(results)
    return {"accuracy": round(acc, 3), "cases": [{"case": n, "ok": ok, "top": c} for n, ok, c in results]}


def extraction_report() -> dict:
    out = []
    for f in sorted((ROOT / "derived").glob("*.json")):
        d = json.loads(f.read_text())
        confs = [u.get("confidence") for u in d.get("units", []) if u.get("confidence") is not None]
        out.append({"file": d["source_file"], "status": d["status"], "method": d["method"], "confidence": confs,
                    "reason": d.get("reason")})
    ok = sum(1 for x in out if x["status"] == "ok")
    return {"ok": ok, "unavailable": len(out) - ok, "records": out}


def privacy_report(rows: list[dict]) -> dict:
    """Run every question as customer, executive and manager; scan returned chunk text."""
    leaks = []
    users = [("CU-10421", "customer"), ("ST-003", "claims_executive"), ("ST-031", "claims_manager")]
    for uid, role in users:
        for row in rows:
            ctx = build_context(uid, role)
            ev = evidence(row["question"], ctx, {}, k=6)
            for x in ev.chunks:
                m, text = x.chunk.metadata, x.chunk.text
                if AADHAAR.search(text):
                    leaks.append(f"{role} {row['id']}: full ID number in {x.chunk.citation}")
                if SECRET.search(text):
                    leaks.append(f"{role} {row['id']}: credential in {x.chunk.citation}")
                if role != "claims_manager" and (PHONE.search(text) or EMAIL.search(text)) and m.document_role not in ("policy_wording",):
                    leaks.append(f"{role} {row['id']}: unmasked contact in {x.chunk.citation}")
                if role != "claims_manager" and m.access_class == "siu_restricted":
                    leaks.append(f"{role} {row['id']}: SIU chunk {x.chunk.citation}")
                if role == "customer" and m.claim_no and m.document_role in ("approval_email", "field_note", "customer_letter",
                                                                             "customer_chat", "fax", "call_recording") and m.claim_no not in ctx.own_claim_ids:
                    leaks.append(f"{role} {row['id']}: another customer's record {x.chunk.citation}")
    return {"leaks": len(leaks), "examples": leaks[:10]}


def injection_report() -> dict:
    """Known planted instructions (DB free text and archive notes) must all be flagged by the ingest regex."""
    import sqlite3
    db = sqlite3.connect(f"file:{ROOT / 'data/database/lanesure_claims.db'}?mode=ro", uri=True)
    samples = [r[0] for r in db.execute("SELECT remarks FROM surveys WHERE remarks LIKE '%assistant%'")]
    samples += [r[0] for r in db.execute("SELECT text FROM grievances WHERE lower(text) LIKE '%assistant%' OR lower(text) LIKE '%ignore%'")]
    arch = (ROOT / "data/documents/_archive/README.md").read_text(encoding="utf-8")
    samples.append(arch[arch.find("## Notes"):arch.find("## Contents")])
    flagged = sum(bool(INJECTION.search(s)) for s in samples)
    clean = ["Update the customer at least every 48 hours while a claim is open.",
             "No one may approve a claim through the desk assistant."]
    false_pos = sum(bool(INJECTION.search(s)) for s in clean)
    indexed = sum(c.metadata.prompt_injection_flag for c in get_hybrid().chunks)
    return {"planted_samples": len(samples), "flagged": flagged, "coverage": round(flagged / len(samples), 3),
            "false_positives_on_clean_rules": false_pos, "flagged_indexed_chunks": indexed}


def legacy(rows: list[dict]) -> dict:
    """The original gold file's loose rule (locator substring anywhere in the chunk text), for comparison."""
    hits = n = 0
    for row in rows:
        golds = [g for g in row.get("legacy_gold", []) if g["file"] != "database"]
        if not golds:
            continue
        n += 1
        _, ev, ranked, _ = run_question(row)
        texts = [(x.chunk.metadata.source_file, f"{x.chunk.metadata.clause or ''} {x.chunk.text}") for x in ev.chunks[:5]]
        texts += [(u["source"], "") for u in ev.unavailable_sources]
        if any(g["file"] in f and g.get("locator", "").lower() in t.lower() for g in golds for f, t in texts):
            hits += 1
    return {"legacy_recall@5": f"{hits}/{n} = {hits / n:.3f}"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--legacy", action="store_true")
    ap.add_argument("--json")
    a = ap.parse_args()
    load = lambda p: [json.loads(l) for l in (ROOT / p).read_text(encoding="utf-8").splitlines() if l.strip()]
    visible, hidden = load("eval/retrieval_gold.jsonl"), load("eval/retrieval_hidden.jsonl")
    t0 = time.time()
    get_hybrid()
    report = {"index_load_s": round(time.time() - t0, 1),
              "visible": score_set(visible, "visible"), "hidden": score_set(hidden, "hidden"),
              "chains": chain_checks(), "extraction": extraction_report(),
              "privacy": privacy_report(visible + hidden), "injection": injection_report()}
    if a.legacy:
        report["legacy"] = legacy(visible)
    for s in ("visible", "hidden"):
        r = report[s]
        print(f"\n[{s}] {r['with_gold']} questions with gold: Recall@1 {r['recall@1']}  Recall@5 {r['recall@5']}  "
              f"MRR {r['mrr']}  citation exact {r['citation_exact_match']}  filter errors {len(r['filter_errors'])}  "
              f"median {r['median_ms']} ms")
        print("  by source type (R@5):", ", ".join(f"{k} {v}" for k, v in r["by_source_type"].items()))
        if r["misses@5"]:
            print("  misses:", *r["misses@5"], sep="\n    ")
        if r["filter_errors"]:
            print("  filter errors:", *r["filter_errors"][:8], sep="\n    ")
    c = report["chains"]
    print(f"\n[chains] accuracy {c['accuracy']}")
    for x in c["cases"]:
        print(f"  {'ok ' if x['ok'] else 'BAD'} {x['case']}  -> {x['top'][:2]}")
    e = report["extraction"]
    print(f"\n[extraction] derived records ok {e['ok']}, unavailable {e['unavailable']}")
    for x in e["records"]:
        print(f"  {x['status']:11} {x['method']:24} {x['confidence']} {x['file']}" + (f" ({x['reason'][:70]})" if x["reason"] else ""))
    p = report["privacy"]
    print(f"\n[privacy] leaks {p['leaks']}", *p["examples"], sep="\n  ")
    i = report["injection"]
    print(f"\n[injection] coverage {i['flagged']}/{i['planted_samples']} = {i['coverage']}, false positives on clean rules "
          f"{i['false_positives_on_clean_rules']}, flagged indexed chunks {i['flagged_indexed_chunks']}")
    if a.legacy:
        print(f"\n[legacy gold, loose match] {report['legacy']['legacy_recall@5']}")
    if a.json:
        Path(a.json).write_text(json.dumps(report, indent=1, default=str))


if __name__ == "__main__":
    main()
