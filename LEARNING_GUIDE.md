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

---

## Phase 1: Task 1 Core — Polite Sitemap Crawler, HTML Parser & Incremental Sync Engine

### Objective
Build the ingestion backbone of the Knowledge Brain: discover all support articles from Brilliant Directories' XML sitemap, crawl politely without overloading the target server, extract clean section-structured text and screenshot metadata, and perform **daily incremental synchronization** (insert new, update modified, skip unchanged, soft-delete removed).

### Key Technical Terms to Know for Your Review
- **Exponential Backoff with Jitter:** When an HTTP request fails transiently (`429 Too Many Requests`, `5xx`, or timeout), wait `base * 2^attempt + small_random_jitter` (or obey `Retry-After`) before retrying. Adding jitter prevents multiple workers from retrying in lockstep ("thundering herd").
- **Conditional HTTP Requests (`ETag` / `Last-Modified` -> `304 Not Modified`):** Sending `If-None-Match` and `If-Modified-Since` headers lets the server reply with an empty `304` when nothing changed, saving bandwidth and skipping HTML parsing.
- **Content Hashing (`SHA-256`):** Computing a deterministic hash over normalized article title, category, sections, and image URLs. If wrapper HTML (ad banners, timestamps, script tags) changes without altering article meaning, the hash stays identical so we avoid costly re-indexing.
- **Idempotency & Checkpointing:** Recording each processed URL in `crawl_checkpoints` (`job_id, url, outcome`). If a crawl crashes mid-run and resumes with `resume_job_id`, completed URLs are skipped and counters are recomputed from checkpoints without double-counting.
- **Soft Deletion (`status = 'deleted'`):** Instead of hard-deleting rows (which would break historical citations or audit trails), articles removed from the full sitemap are marked `status = 'deleted'` and excluded from active queries and retrieval. Crucially, **bounded runs (`max_articles` set)** never soft-delete articles outside the slice.

### Data Flow (Phase 1)
1. `POST /crawl/sync` creates a `crawl_jobs` row (`status = 'running'`) and schedules `CrawlerEngine.run_sync()`.
2. `fetch_sitemap_entries()` parses `<urlset>` or recursive `<sitemapindex>` XML into deduplicated article `SitemapEntry` records.
3. Bounded concurrency (`asyncio.Semaphore`) + `PoliteRateLimiter` paces `fetch_with_backoff()` requests.
4. `parse_article_html()` strips navigation/scripts/vote widgets, extracts heading-anchored sections and image metadata (`image_url`, `alt_text`, `surrounding_text`), and computes `content_hash`.
5. `KnowledgeDatabase.upsert_article()` classifies each URL as `new`, `modified`, or `unchanged`, updates `articles`, and checkpoints into `crawl_checkpoints`.
6. On full-sitemap runs (`max_articles is None`), `soft_delete_missing_articles()` marks any active URL missing from the sitemap as `deleted`.

### Live-Review Modification Drill (Phase 1)
- *Question:* "What happens if someone runs a test crawl with `max_articles=5` after we already indexed 300 articles—will it soft-delete the other 295?"
- *Answer:* No. In `CrawlerEngine.run_sync()`, `soft_delete_missing_articles()` is guarded by `if max_articles is None:`, so partial/bounded test runs never mark unseen articles as deleted.
