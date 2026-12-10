# AI Tech Consultant — Agency Operations Platform

An agency automation platform built with **three strictly isolated services** and an operational web console to eliminate product-knowledge lookup bottlenecks, customer email drafting delays, and scope-creep quoting errors.

## Architecture & Strict Service Boundaries

| Service | Stack | Port | Responsibility |
| :--- | :--- | :---: | :--- |
| **Task 1: Knowledge Brain** | Python 3.11+ / FastAPI / SQLite / ChromaDB + BM25 | `8001` | Polite sitemap crawler, Claude Vision screenshot cache, hybrid RAG with citations, human escalations ([API Contract](shared-docs/API_CONTRACT.md)) |
| **Task 2: Inbox Agent** | Strict TypeScript / Express / `zod` / `better-sqlite3` | `8002` | Email triage, Task 1 HTTP grounding, LCS word/char diffs, versioned prompt feedback, 20-approval autonomy state machine |
| **Task 3: Meeting to Scope** | Python 3.11+ / FastAPI / Pydantic v2 / `aiosqlite` | `8003` | 4-agent transcript-to-SOW pipeline, Task 1 feasibility checks, human approval gate, follow-up baseline diffing |
| **Frontend UI** | React 19 / Vite / Strict TypeScript / Tailwind CSS | `5173` | Unified operations console across Tasks 1–3 and System Evals & Health |

> Services communicate **exclusively via HTTP/JSON**. Tasks 2 and 3 never import Task 1 Python code or read Task 1's SQLite/Chroma files directly.

## Prerequisites & Setup

- **Python 3.11+** (tested on `3.13.11` in `.venv`) and **Node.js 20+ / npm** (tested on `v24.20.0`).
- Copy `.env.example` to `.env` and set `ANTHROPIC_API_KEY`.
- Install dependencies once:
  - Python: `.venv\Scripts\python.exe -m pip install -r task1-knowledge-brain\requirements.txt`
  - Task 2: `npm --prefix task2-inbox-agent install`
  - Frontend: `npm --prefix frontend install`

## Single-Command Startup

```bash
python run.py --check   # Preflight toolchain, .env, and port readiness
python run.py           # Starts Tasks 1, 2, 3, and Frontend UI together (Ctrl+C stops all)
```

Open **`http://localhost:5173`** for the Operations UI, or **`http://localhost:8001/docs`** and **`http://localhost:8003/docs`** for Swagger OpenAPI docs.

## Testing & Evaluation Highlights

```bash
pytest task1-knowledge-brain/tests -v                        # 11 passed, 1 skipped (live slice via RUN_LIVE_TESTS=1)
npm --prefix task2-inbox-agent run typecheck && npm --prefix task2-inbox-agent test  # tsc clean, 6/6 Vitest passed
pytest task3-meeting-to-scope/tests -v                       # 3/3 passed
npm --prefix frontend run build                              # tsc -b && vite build clean
python evals/run_evals.py                                    # 75-case benchmark -> evals/results.json & results.csv
```

See [EVALS.md](EVALS.md) for the 75-case Haiku vs. Sonnet benchmark, [DESIGN.md](DESIGN.md) for architecture & failure modes, [AI_LOG.md](AI_LOG.md) for engineering notes, and [LEARNING_GUIDE.md](LEARNING_GUIDE.md) for the live-review study guide.
