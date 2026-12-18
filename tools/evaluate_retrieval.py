"""Measure whether gold evidence is present in retriever top-k results."""

from __future__ import annotations

import json
import importlib.util
from collections import defaultdict
from pathlib import Path

from app.rag.ingest import IngestionConfig, ingest_data_room
from app.rag.models import RetrievalQuery
from app.rag.retrieval import HybridRetriever


def matches(result, gold):
    metadata = result.chunk.metadata
    searchable = " ".join(filter(None, [metadata.clause, metadata.section, metadata.sheet, result.chunk.text]))
    file_match = gold["file"] == "database" or gold["file"] in metadata.source_file or gold["file"] in metadata.source_path
    return file_match and gold.get("locator", "").lower() in searchable.lower()


def main():
    root = Path(__file__).parents[1]
    missing = [name for name in ("pypdf", "openpyxl") if importlib.util.find_spec(name) is None]
    if missing:
        names = ", ".join(missing)
        raise SystemExit(
            f"Missing evaluator dependencies: {names}. "
            "Run `python -m pip install -r app/requirements.txt` and retry."
        )
    chunks = ingest_data_room(IngestionConfig(root / "data"))
    retriever = HybridRetriever(chunks)
    rows = [json.loads(line) for line in (root / "eval/retrieval_gold.jsonl").read_text().splitlines() if line.strip()]
    # The current retriever evaluates document evidence only. Pure SQL golds
    # are retained in the manifest for the later router/SQL evaluator.
    eligible = [row for row in rows if any(gold["file"] != "database" for gold in row["gold"])]
    results_by_k = {}
    for k in (1, 5):
        hits = 0
        misses = []
        for row in eligible:
            results = retriever.search(RetrievalQuery(row["question"]), top_k=k)
            if any(matches(result, gold) for result in results for gold in row["gold"]):
                hits += 1
            else:
                misses.append(row["id"])
        results_by_k[k] = (hits, misses)
        print(f"recall@{k}: {hits}/{len(eligible)} = {hits / len(eligible):.3f}")

    print("\nby source_type (Recall@5):")
    groups = defaultdict(list)
    for row in eligible:
        groups[row["source_type"]].append(row)
    top5_misses = set(results_by_k[5][1])
    for source_type in sorted(groups):
        group = groups[source_type]
        hit_count = sum(1 for row in group if row["id"] not in top5_misses)
        print(f"  {source_type}: {hit_count}/{len(group)} = {hit_count / len(group):.3f}")

    print("\nRecall@5 misses:")
    print("  " + ", ".join(results_by_k[5][1]) if results_by_k[5][1] else "  none")


if __name__ == "__main__":
    main()
