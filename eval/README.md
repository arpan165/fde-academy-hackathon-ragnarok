# Our own tests

| File | What it is | Run |
|---|---|---|
| `retrieval_gold.jsonl` | The 45 scenario questions with the file and **own clause** that decides each one (original locators kept as `legacy_gold`) | `PYTHONPATH=. python tools/evaluate_retrieval.py` |
| `retrieval_hidden.jsonl` | 31 unseen variants: other claims, dates, cities, wording, Hinglish and roles | same command, reported separately |
| `challenge_l5_questions.jsonl` + `challenge_l5_key.jsonl` | 22 scenarios (23 questions) harder than Level 4: multi-hop, temporal, conflicts, privacy traps, injection, hypotheticals, multi-turn. Each key row has a `why` with the facts checked in `data/` | `python tools/runner.py --url http://127.0.0.1:8000/ask --questions eval/challenge_l5_questions.jsonl --out challenge.jsonl && python tools/score.py --key eval/challenge_l5_key.jsonl --answers challenge.jsonl` |

Results and how each failure changed the design: [EVALUATION.md](../EVALUATION.md). The pytest suite (`python -m pytest -q`)
adds 215 unit, integration and security tests, including a role access matrix.
