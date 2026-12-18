# Evaluation

## Scorecard

[Your points by level from SCORECARD.md, and which scenarios still fail, and why.]

## Retrieval

The retrieval gold set is `eval/retrieval_gold.jsonl`. It contains all 45 official
scenarios, their deciding file/locator, and their source type. Pure database-only
rows remain in the manifest for the SQL/router evaluator; the current document
retriever evaluator reports the document-bearing rows separately.

Run the lexical baseline with:

```bash
PYTHONPATH=. python tools/evaluate_retrieval.py
```

Initial lexical baseline on the current branch:

```text
document-bearing scenarios: 37
Recall@1: 4/37 = 0.108
Recall@5: 13/37 = 0.351
```

These are the baseline numbers before adding OCR, embeddings, reranking and
cross-reference following. The evaluator also reports Recall@5 grouped by
`source_type` and prints the missed scenario IDs so retrieval failures can be
traced to the missing modality or routing rule.

## Your own tests

[How many questions you added in `eval/`, why you chose them, and the one command that runs them.]

## One improvement you measured

| What you changed | Points before | Points after | Kept? |
|---|---|---|---|
| | | | |

## Anything else you measured (optional)

[Answer time, cost per answer, OCR accuracy, or a RAGAS, DeepEval or promptfoo run.]
