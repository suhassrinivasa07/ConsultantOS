# LEARNING_GUIDE.md — AI Tech Consultant Architectural & Code Walkthrough

This is a **living study guide** updated after every implementation phase so you can confidently explain every design decision, trace data flows end-to-end, and perform live code modifications during a 30-minute technical review.

---

## System Overview (Big Picture)

We are building **one connected agency operations platform** out of **three isolated backend services** plus **one unified frontend**:

1. **Task 1 (`task1-knowledge-brain/`, Python/FastAPI, port `8001`):** Single source of truth for product documentation. Crawls Brilliant Directories support docs, extracts text + screenshot UI details via Claude Vision, serves grounded RAG answers with citations, and manages human escalations.
2. **Task 2 (`task2-inbox-agent/`, Strict TypeScript/Node, port `8002`):** Triages customer emails, calls Task 1 over HTTP for verified facts, tracks exact human edit diffs, and enforces the 20-consecutive-unedited-approval autonomy gate.
3. **Task 3 (`task3-meeting-to-scope/`, Python/FastAPI, port `8003`):** Multi-agent pipeline that turns client meeting transcripts into feasibility-checked Scopes of Work (by calling Task 1 over HTTP), estimates hours, diffs follow-up meetings against human-approved baselines, and gates client proposals behind human approval.
4. **Frontend (`frontend/`, React + Vite + TS, port `5173`):** Unified operations UI connecting to Tasks 1, 2, and 3 over HTTP.

---

## Phase 0: Repository Setup, Architecture Contracts & Single-Command Runner

### Why We Built This First
Before writing any AI logic, we locked down **strict service boundaries** and a **single-command entrypoint**:
- If Task 2 or Task 3 ever imported Task 1's Python functions or read Task 1's SQLite file directly, services would become tightly coupled and impossible to deploy or swap independently.
- Freezing Task 1's REST contract in [`shared-docs/API_CONTRACT.md`](shared-docs/API_CONTRACT.md) first means Task 1, Task 2, Task 3, and the Frontend all agree on exact JSON request/response shapes and error envelopes.

### Key Terms to Know for Your Review
- **Service Boundary / Contract-First Design:** Defining the HTTP/JSON interface (`API_CONTRACT.md`) before implementing services so different languages (Python + TypeScript) integrate cleanly without sharing code or databases.
- **Standard Error Envelope:** Returning consistent `{"error": {"code", "message", "details"}}` payloads on failures so callers (like Task 2's `zod` validator or the Frontend) can handle errors uniformly instead of crashing on unexpected HTML/stack traces.
- **Graceful Shutdown (`SIGINT` / `SIGTERM`):** Catching `Ctrl+C` in `run.py` and terminating child processes cleanly before escalating to `kill()`, avoiding orphaned background servers locking ports `8001–8003`.

### Code Walkthrough (`run.py`)
1. `load_dotenv(env_path)`: Reads `.env` line-by-line into `os.environ` using `os.environ.setdefault(...)` so real shell environment variables still take precedence, and never prints secret values.
2. `build_launch_command(spec, python_exe)`: Inspects whether each service's real entrypoint exists yet (`app/main.py` for Python services, `src/server.ts` for Task 2, `src/main.tsx` for Frontend). In Phase 0 it returns `None`, allowing `python run.py` to degrade gracefully into a preflight check instead of crashing.
3. `run_preflight_check()`: Validates Python 3.11+, Node.js, npm, Git, `.env` presence, masked `ANTHROPIC_API_KEY` status, service readiness, and probes `/health` ports safely.

### Live-Review Modification Drill (Phase 0)
- *Question:* "How would you add a 4th microservice (e.g., Billing Service on port 8004) to `run.py`?"
- *Answer:* Add a `ServiceSpec` entry in `build_service_specs()`, add its launch command rule in `build_launch_command()`, and document its `/health` endpoint in `shared-docs/API_CONTRACT.md`.
