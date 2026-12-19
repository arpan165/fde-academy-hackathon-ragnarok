# LaneSure Claims Assistant

**Built at FDE Academy Hackathon RAGnarök** · FDE Academy Founding Summit, Goa · 18 to 19 December 2026 · Hiring partner: Algoleap

A claims-desk assistant for LaneSure's customers, claims executives and claims managers: it answers in plain words from the policy documents and the claims database, computes amounts in code, names the clause that decides every answer, and only ever shows each person what their role allows.

| | |
|---|---|
| Live assistant | https://fde-academy-hackathon-ragnarok-42610058276.asia-south1.run.app/ask · try it at [/docs](https://fde-academy-hackathon-ragnarok-42610058276.asia-south1.run.app/docs) · chatbot with voice input at [/ui](https://fde-academy-hackathon-ragnarok-42610058276.asia-south1.run.app/ui) (demo logins in [docs/USER_LOGINS.md](docs/USER_LOGINS.md)) |
| Video walkthrough | [link, 8 to 10 minutes, see hackathon/VIDEO.md] |
| Team | Arpan Samariya ([@arpan165](https://github.com/arpan165)) · Tanya Sinha ([@tanya732](https://github.com/tanya732)) · Ajay Bundele ([@achieversclub1980-VSmart](https://github.com/achieversclub1980-VSmart)); see [TEAM.md](TEAM.md) |

## What it does

- **Exact amounts, computed and explained.** "Work out the payable amount on claim CL-26-0004802." → ₹35,970 under
  wording v4: parts 37,500 − depreciation 6,030 + labour 6,000 − deductible 1,500, each figure traced to its clause.
  Payable amounts, total losses, approval authority and deadlines come from code, never from the model.
- **The rule in force on the right date.** "Up to what estimate can a collision claim be assessed on photographs
  today?" → ₹60,000 (circular 43); asked for 1 October 2026 → ₹75,000 (circular 33, later withdrawn by 36). A
  supersession resolver reads withdrawals, replacements, endorsements and loss- or intimation-date windows from the
  documents themselves, including scanned circulars.
- **Messy files, read honestly and shown safely.** "What odometer reading did the surveyor record on claim
  CL-26-0002811?" → 1,62,400 km, the correction, not the struck-through 98,400 on a handwritten note. Scans, a
  recording and a chat screenshot are read offline with confidence scores; the illegible fax is reported as
  unreadable, never guessed. Customers see only their own claims; full ID numbers are masked for every role.

## How it works

![LaneSure claims assistant architecture](docs/architecture.png)

Interactive version with PNG/PDF export: [`docs/architecture.html`](docs/architecture.html). How each correction got the
score from 2 to 110 is in [LEARNING.md](LEARNING.md).


## Run it on your laptop

```bash
pip install -r app/requirements.txt
cp app/.env.example app/.env        # then paste your keys into app/.env
python -m app.main                  # serves http://localhost:8000/ask
```

Environment (`app/.env`, never committed): `ANTHROPIC_API_KEY` (Claude, first in the answer chain; `CLAUDE_MODEL`
defaults to `claude-opus-5-5`), `GROQ_API_KEY` and `OPENROUTER_API_KEY` (free fallbacks, in that order),
`SIU_PDF_PASSWORD` (opens the SIU file for claims managers at runtime). Offline extraction for scans, images and
audio: `python -m app.rag.extract` (needs Tesseract + Poppler; `faster-whisper` for audio). For LangSmith tracing,
set `LANGSMITH_API_KEY`, `LANGSMITH_TRACING=true`, and `LANGSMITH_PROJECT=lanesure`. The request pipeline and
LLM calls are traced automatically; `LANGSMITH_ENDPOINT` is optional for the default cloud endpoint.

## MCP server

The same authorized LaneSure pipeline is available to MCP clients through `app/mcp_server.py`:

```bash
python -m app.mcp_server
```

It exposes `ask_lanesure` and `lanesure_health` over stdio. Configure an MCP client to launch the command from the
repository root, and keep `app/.env` available so the server can load the same keys and LangSmith settings.

## Results

| Test | Result |
|---|---|
| RAGnarök scenarios, from [SCORECARD.md](SCORECARD.md) (run against the live URL) | **110 of 110** checked, plus voice (D9) in the video |
| Our harder-than-Level-4 challenge set (`eval/challenge_l5_*`) | 22 of 22 scenarios (16 of 22 on the first, blind run) |
| Retrieval, deciding clause in the top 5 (`eval/retrieval_*`) | Recall@5 0.917 on the scenario questions, 0.968 on 31 unseen variants; 0 privacy leaks |
| Unit and integration tests (`python -m pytest -q`) | 215 passing, including a 28-probe role access matrix |

The details are in [EVALUATION.md](EVALUATION.md), the product brief in [PRD.md](PRD.md), the key decisions in
[DECISIONS.md](DECISIONS.md), the night's corrections in [LEARNING.md](LEARNING.md) and the infrastructure in
[docs/INFRASTRUCTURE.md](docs/INFRASTRUCTURE.md).

## Screenshots

| | |
|---|---|
| ![API docs](screenshots/01_api_docs.png) | ![Chatbot sign-in](screenshots/02_chatbot_signin.png) |
| ![Payable amount from /ask](screenshots/03_ask_payable_B4.png) | ![Scorecard 110 of 110](screenshots/05_scorecard_110.png) |

## Built with

- **Models:** Claude Opus 5.5 (Anthropic API) for answer phrasing and the handwritten-note vision read; Groq
  `openai/gpt-oss-120b` and OpenRouter free models (Nemotron 3.5, Gemma 4) as fallbacks; `BAAI/bge-small-en-v1.5`
  embeddings and `ms-marco-MiniLM-L-6-v2` reranker (ONNX via fastembed, on CPU); faster-whisper `small` for the
  recording. The models never compute amounts.
- **Libraries:** Python 3.12, FastAPI, Pydantic, rank-bm25, qdrant-client (embedded), fastembed, pypdf + cryptography,
  python-docx, openpyxl, Tesseract + Poppler, Streamlit, LangSmith, pytest.
- **Cloud:** Google Cloud Run (asia-south1), Cloud Build, Artifact Registry, Secret Manager.
- **AI coding tools:** Claude Code.

---

*LaneSure General Insurance is a fictional company. Every name, number and record in this repository is synthetic.*
