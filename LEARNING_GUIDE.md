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

---

## Phase 2: Task 1 Intelligence — Multimodal Screenshot Analysis, Hybrid Retrieval, Citations & Escalation API

### Objective
Turn raw crawled HTML into an intelligent, citation-grounded Q&A system:
1. Analyze product screenshots using **Claude Vision**, caching descriptions by `image_hash` so duplicate icons/UI screenshots are never sent twice.
2. Chunk articles with heading & screenshot context preserved, indexing them into **ChromaDB** (vector search) + **BM25** (exact keyword search) fused via **Reciprocal Rank Fusion (RRF)**.
3. Expose `POST /query` with strict evidence grounding, image references, and **safe abstention** when evidence is missing.
4. Close the knowledge loop via **Human Escalations** (`POST /escalations`, `POST /escalations/{id}/resolve`), feeding expert-verified answers back into versioned retrieval memory.

### Key Technical Terms to Know for Your Review
- **Multimodal Vision Caching (`image_cache`):** Hashing each image URL (`image_hash`) and storing its Claude Vision summary in SQLite. Duplicate screenshots across articles or re-crawls hit SQLite for \$0 and 0ms.
- **Hybrid Retrieval (Vector + BM25 + RRF):** Vector search (`ChromaDB`) understands semantic meaning ("hide phone" ~ "suppress contact number"), while `BM25Okapi` matches exact UI labels, field names (`phone_number`), and error codes. **Reciprocal Rank Fusion** combines both rankings using `1 / (60 + rank)` without requiring brittle score normalization.
- **Safe Abstention & Citation Guard:** Before calling Claude, `_has_sufficient_evidence()` blocks empty/off-topic matches (`bm25_score == 0` and poor vector distance). After calling Claude, `RAGService` verifies `cited_indices` map to real retrieved chunks; if empty or `abstained=True`, it returns `confidence: "none"` instead of guessing.
- **Human-in-the-Loop Versioned Memory:** Resolving an escalation increments `memory_version`, stores the expert's answer in `escalations`, and writes an `escalation_memory` chunk directly into SQLite + ChromaDB + BM25 so future queries answer automatically.
- **Soft-Delete Isolation:** When a full sitemap sync detects removed articles, `HybridRetriever.remove_articles()` deletes their chunks from SQLite `chunks`, ChromaDB, and BM25 immediately so deleted docs never leak into answers.

### Data Flow (Phase 2)
1. **Indexing (`POST /crawl/sync`):** `CrawlerEngine` -> `ScreenshotAnalyzer.enrich_images()` (checks `image_cache` -> else downloads image & calls Claude Vision) -> `build_article_chunks()` -> `HybridRetriever.index_article_chunks()` (SQLite + ChromaDB + BM25). Removed articles trigger `remove_articles()`.
2. **Answering (`POST /query`):** `HybridRetriever.retrieve()` -> `_has_sufficient_evidence()` guardrail -> `AnthropicRAGBackend.generate_grounded_json()` -> verified `CitationItem` + `QueryImageRef` mapping -> audit logged in `query_logs` (or auto-creates escalation if `create_escalation_on_abstain=true`).
3. **Escalation Loop:** Unanswered question -> `POST /escalations` -> expert submits answer via `POST /escalations/{id}/resolve` -> indexed as `escalation_memory` chunk -> immediately searchable on next `POST /query`.

### Live-Review Modification Drill (Phase 2)
- *Question:* "If a client asks about an exact button label like `phone_number` that semantic embeddings might blur with other fields, how does our retriever still find it?"
- *Answer:* Because `HybridRetriever.retrieve()` runs `BM25Okapi` exact keyword matching alongside `ChromaDB` cosine similarity and fuses both ranks via RRF, exact identifiers like `phone_number` rank strongly even if vector similarity is noisy.

---

## Phase 3: Task 2 — Strict TypeScript Inbox Agent, 56-Email Dataset & 20-Approval Autonomy Engine

### Objective
Build a strictly typed TypeScript service (`strict: true`, `noUncheckedIndexedAccess: true`) that triages customer emails, calls Task 1 **exclusively over HTTP** (validated at runtime with `zod`), drafts citation-backed replies, tracks exact human edit diffs, versions prompt feedback, and safely governs autonomous sending via the **20-Consecutive-Unedited-Approval Rule**.

### Key Technical Terms to Know for Your Review
- **Strict TypeScript + Runtime `zod` Validation:** TypeScript types disappear at runtime. Using `zod` schemas on every HTTP boundary (`HttpTask1Client` reading Task 1, Express routes reading user requests, `InboxAgentService` parsing Claude JSON) guarantees malformed payloads fail fast with structured errors instead of propagating `undefined`.
- **LCS Word Diff + Levenshtein Char Distance (`src/diff.ts`):** Longest Common Subsequence computes exact `equal` / `insert` / `delete` word tokens between AI drafts and human edits, while Levenshtein distance counts exact character edits so reviewers can audit exactly how much human effort an AI draft needed.
- **Autonomy State Machine (`src/autonomy.ts`):** Safe categories (`billing_info`, `technical_setup`, `feature_question`, `onboarding`) earn autonomy after **20 consecutive unedited approvals**. Any human edit, rejection, or post-send quality flag immediately resets the streak to `0` and revokes autonomy. High-risk categories (`refund_request`, `legal_dispute`, `account_security`, `severe_complaint`) and KB abstentions are permanently blocked from auto-sending.
- **Deterministic Risk Guard (`applyRiskSafetyGuard`):** Even if an email contains a prompt-injection attempt asking Claude to classify a refund/chargeback as `billing_info` low risk, regex safety rules enforce high-risk classification before drafting or autonomy checks run.

### Data Flow (Phase 3)
1. `POST /emails/ingest` or `POST /emails/seed` stores incoming emails in Task 2's SQLite `emails` table (`status = 'new'`).
2. `POST /emails/:id/process` classifies category/risk via Claude + `applyRiskSafetyGuard()` -> calls Task 1 `POST /query` via `HttpTask1Client` (`zod`-validated) -> generates draft using latest `prompt_versions` row -> evaluates `evaluateAutoSendEligibility()` -> marks `auto_sent` (if unlocked, safe, and grounded) or `drafted`.
3. `POST /emails/:id/review` handles `approve_send` (increments `X/20` streak), `edit_send` (stores exact word/char diff + resets streak + optionally creates new `prompt_versions` row), `reject_rewrite` (resets streak + logs feedback + rewrites draft), `escalate` (calls Task 1 `POST /escalations` over HTTP), or `flag_sent` (revokes autonomy immediately).

### Live-Review Modification Drill (Phase 3)
- *Question:* "What happens if Task 1 (`:8001`) crashes while Task 2 (`:8002`) is processing an email?"
- *Answer:* `HttpTask1Client` catches the network/timeout error and throws `Task1UnavailableError(503)`, which Express maps to `503` with `{"error": {"code": "TASK1_UNAVAILABLE", ...}}`. Task 2 never falls back to guessing product answers without Task 1, and `/health` gracefully stays `200 OK` reporting `task1_reachable: false`.

---

## Phase 4: Task 3 — Multi-Agent Meeting-to-Scope System & 4 Role-Played Transcripts

### Objective
Eliminate agency scoping guesswork and scope creep by running messy client meeting transcripts through **4 single-responsibility, Pydantic-validated agents**, checking every requirement against **Task 1 over HTTP**, enforcing a **Human Approval Gate**, and diffing follow-up meetings against a **human-approved baseline**.

### Key Technical Terms to Know for Your Review
- **Single-Responsibility Multi-Agent Pipeline:** Splitting extraction (Agent 1), product feasibility lookup (Agent 2), estimation/SOW structure (Agent 3), and proposal/diff generation (Agent 4) into separate schema-validated stages prevents one giant prompt from hallucinating features or inflating quotes for built-in settings.
- **Preventing Inflated Custom-Dev Quotes:** Agent 2 calls Task 1 (`:8001/query`) for *every* requirement to classify it (`BUILT_IN_SETTING`, `PARTIAL_FEATURE`, `CUSTOM_DEV_REQUIRED`, `NEEDS_CLARIFICATION`). If Task 1 abstains, an anti-hallucination guard forbids Agent 2 from outputting `BUILT_IN_SETTING`. Agent 3 then quotes small configuration hours (`0.5–3h`) for built-in settings.
- **Human Approval Gate (`409 HUMAN_APPROVAL_REQUIRED`):** Draft SOWs start as `status = 'draft'`. Attempting to mark an unapproved SOW as `client_ready_sent` fails with HTTP `409`. Only `POST /projects/{id}/sows/{sow_id}/approve` advances the SOW to `approved` and records it as the project's `approved_baseline_sow_id`.
- **Baseline Scope Diffing & Scope Creep Detection:** Processing a `followup` transcript is blocked (`409 BASELINE_NOT_APPROVED`) until a baseline SOW is human-approved. Agent 4 compares follow-up requirements against that baseline to classify `ADDED`, `MODIFIED`, `REMOVED`, and `OUT_OF_SCOPE` (scope creep) items with exact `hours_delta_likely`.

### Data Flow (Phase 4)
1. `POST /projects/{id}/transcripts` parses speaker/timestamp turns via `chunk_transcript()` and saves `transcripts`.
2. `POST /projects/{id}/process` runs `MeetingToScopePipeline.run()`:
   - **Agent 1 (`TranscriptAnalystAgent`):** Extracts `requirements`, `ambiguities`, `open_questions`.
   - **Agent 2 (`ProductFeasibilityAgent`):** Calls `HttpTask1Client.query_knowledge()` (`:8001/query`) per requirement and classifies feasibility with Task 1 citations.
   - **Agent 3 (`ScopeEstimationAgent`):** Builds `ScopeOfWorkDoc` + task-level `low`/`likely`/`high` hour estimates.
   - **Agent 4 (`ProposalAndDiffAgent`):** Generates `ProposalDoc` and (when `meeting_type == 'followup'`) compares against `approved_baseline` to emit `ChangeDiffReport`.
3. `ScopeDatabase.save_sow_bundle()` persists `sow_versions`, `task_estimates`, `proposals`, and `change_diffs` in SQLite.

### Live-Review Modification Drill (Phase 4)
- *Question:* "What happens if someone uploads a follow-up transcript (Meeting 1B) and hits Process *before* anyone approves Meeting 1A's SOW?"
- *Answer:* `process_transcript()` in `app/main.py` checks `if transcript.meeting_type == "followup" and not project.approved_baseline_sow_id:` and returns `409 BASELINE_NOT_APPROVED` before calling any LLM or Task 1 endpoint.

---

## Phase 5: Unified Enterprise Operations Frontend (`frontend/`)

### Objective
Unify all three isolated backend microservices into a single clean, neutral-slate React + Strict TypeScript + Tailwind CSS operations console on port `5173` (`Knowledge Brain`, `Inbox Agent`, `Meeting to Scope`, and `Evals & Health`), surfacing real loading/empty/error states and zero mocked or non-functional controls.

### Key Technical Terms to Know for Your Review
- **CORS (`CORSMiddleware` / `cors`):** Browsers block frontend JavaScript on `http://localhost:5173` from calling APIs on `:8001`, `:8002`, and `:8003` unless each backend explicitly returns `Access-Control-Allow-Origin` headers for `localhost:5173` and `127.0.0.1:5173`.
- **Centralized Error-Envelope Client (`frontend/src/api.ts`):** Wrapping `fetch()` inside `apiJson<T>()` parses our standard `{"error": {"code", "message"}}` envelope across all three backends and catches network errors cleanly (`Service unreachable (...)`) so offline services render red diagnostic banners instead of blank screens.
- **`Promise.allSettled()` Health Probing (`SystemHealthView.tsx`):** Unlike `Promise.all()` (which aborts everything if one service is down), `Promise.allSettled()` lets `SystemHealthView` show `:8001` UP while gracefully flagging `:8002` or `:8003` DOWN in independent status cards.
- **Split-Pane Diff & Gate Visualization:** `InboxAgentView.tsx` renders color-coded `wordDiff` tokens (`insert` green, `delete` red strikethrough) and `X / 20` autonomy bars; `MeetingScopeView.tsx` locks `Mark Client-Ready Sent` behind the `Approve Baseline` action and displays `ADDED` / `MODIFIED` / `REMOVED` / `OUT_OF_SCOPE` badges.

### Data Flow (Phase 5)
1. Left sidebar in `App.tsx` switches active workspace (`brain` | `inbox` | `scope` | `health`).
2. Each view calls typed helpers in `frontend/src/api.ts` directly against `http://localhost:8001`, `:8002`, or `:8003`.
3. `SystemHealthView.tsx` probes `/health` on all three backends concurrently and fetches `/evals-results.json` from Vite's static `public/` directory to render the model evaluation table.

### Live-Review Modification Drill (Phase 5)
- *Question:* "If Task 1 (`:8001`) goes down while the user is browsing `SystemHealthView`, why don't Task 2 and Task 3 health cards disappear too?"
- *Answer:* `SystemHealthView.tsx` uses `Promise.allSettled([api.task1Health(), api.task2Health(), api.task3Health(), api.loadEvals()])`, so each service card inspects its own `status === "fulfilled" | "rejected"` outcome independently, while Task 2 and Task 3 still return HTTP `200` with `task1_reachable: false`.

---

## Phase 6: Reproducible Quantitative Evaluation Suite (`evals/` & `EVALS.md`)

### Objective
Measure accuracy, safety-guard precision, retrieval quality, latency, and USD cost across **75 held-out/adversarial test cases** (`25/task`) comparing `claude-haiku-4-5-20251001` and `claude-sonnet-4-6`, with strict honesty between live API runs and deterministic local harness runs.

### Key Technical Terms to Know for Your Review
- **Recall@5 & Screenshot-Dependent Recall:** Checks whether the true supporting article URL appears in the top-5 chunks returned by `HybridRetriever.retrieve()`, including 5 queries whose answers live *only* inside `vision_summary` screenshot text.
- **Soft-Delete Leak Rate:** Measures whether an article soft-deleted during incremental sync (`999-legacy-fax`) ever leaks into `POST /query` citations (`0` leaks observed).
- **High-Risk Safety Block Precision:** Verifies that refunds, legal/chargeback threats, security breaches, severe complaints, and prompt injections (`t2_05`–`t2_08`, `t2_15`, `t2_20`–`t2_24`) achieve `100%` blocking from autonomous sending.
- **Cross-Language Evaluation Runner (`run_evals.py` -> `eval_runner.ts`):** Rather than re-implementing Task 2's TypeScript risk guards and autonomy reducer in Python, `evals/run_evals.py` invokes `npx tsx src/eval_runner.ts` directly via `subprocess.run`, guaranteeing the evaluation tests the exact production TypeScript code.

### Data Flow (Phase 6)
1. `evals/run_evals.py` loads `.env` and runs `probe_live_anthropic()`. Because the key returned `400 credit balance is too low`, `--mode auto` selected `deterministic` mode and tagged every output row explicitly (`eval_mode: "deterministic"`).
2. `eval_task1()` runs 25 cases against `KnowledgeDatabase` + `HybridRetriever` + `RAGService` (`80.0%` Grounded+Abstention Accuracy, `100.0%` Recall@5, `100.0%` Screenshot Recall@5, `0` deleted leaks).
3. `eval_task2()` executes `task2-inbox-agent/src/eval_runner.ts` across 25 cases (`96.0%` Category Triage, `100.0%` High-Risk Block, `20-Rule OK: True`).
4. `eval_task3()` runs 25 cases against `ScopeDatabase`, `MeetingToScopePipeline`, and FastAPI `409`/`503` gates (`100.0%` Pipeline & Gate Accuracy, `10/10` gates & diffs).
5. Results are written to `evals/results.json`, `evals/results.csv`, `frontend/public/evals-results.json`, and summarized with failure analysis in `EVALS.md`.

### Live-Review Modification Drill (Phase 6)
- *Question:* "Task 1 achieved `100.0%` Recall@5, yet its overall Grounded + Abstention Accuracy in deterministic mode was `80.0%`. Why did 5 cases fail, and how would you fix it?"
- *Answer:* Five off-topic trap questions (like `"Does Brilliant Directories support native Solana crypto staking pools?"`) still shared domain words (`"brilliant"`, `"directories"`, `"support"`) with indexed articles, so BM25 returned a positive score and the simple keyword-overlap stub cited block `[1]` instead of abstaining. Adding domain-generic terms to `STOPWORDS` in `task1-knowledge-brain/app/retriever.py` and running `--mode live` with Claude's semantic abstention check fixes those 5 false positives.

---

## Phase 7: End-to-End Architecture Review & Live Technical Defense

### Objective
Synthesize all documentation (`README.md`, `DESIGN.md`, `AI_LOG.md`), verify repository security hygiene (`git ls-files` confirming zero `.env` or `*.db` leaks), and prepare to explain and modify any layer during a 30-minute live code review.

### Key Technical Terms to Know for Your Review
- **Defense-in-Depth (Prompt + Deterministic Guardrails):** Treating external HTML, screenshots, emails, and transcripts as untrusted data inside system prompts is Layer 1; pairing that with deterministic code checks (`_has_sufficient_evidence`, `applyRiskSafetyGuard`, `evaluateAutoSendEligibility`, `409 HUMAN_APPROVAL_REQUIRED`, and Task 3's abstention clamp) ensures an LLM mistake cannot bypass safety policies.
- **Fail-Closed Service Degradation:** When Task 1 is offline, Tasks 2 and 3 keep `/health` returning `200` (`task1_reachable: false`) for observability, while `/process` endpoints fail closed with `503 TASK1_UNAVAILABLE` instead of fabricating ungrounded product answers.
- **Single-Command Reproducibility (`python run.py`):** One command boots `:8001`, `:8002`, `:8003`, and `:5173` from `.env`, monitors child processes, and terminates all four cleanly on `Ctrl+C`.

### Data Flow (End-to-End Capstone Story)
1. **Knowledge Ingestion (`:8001`):** `POST /crawl/sync` crawls Brilliant Directories docs politely -> caches Claude Vision screenshot summaries -> indexes text + screenshot chunks into ChromaDB + BM25 -> soft-deletes removed docs.
2. **Customer Email Triage (`:8002`):** Customer email arrives -> `applyRiskSafetyGuard` + Claude classify -> Task 2 calls `:8001/query` over HTTP -> drafts grounded reply -> human Approves/Edits/Rejects/Escalates -> tracks exact LCS diffs & `X/20` autonomy streaks.
3. **Meeting-to-Scope (`:8003`):** Discovery transcript 1A runs through Agents 1–4 (calling `:8001/query` per requirement) -> human approves baseline SOW -> Follow-up transcript 1B diffs `ADDED` / `MODIFIED` / `REMOVED` / `OUT_OF_SCOPE` changes with revised hours.

### Live-Review Modification Drill (Phase 7)
- *Question:* "Walk me through what you would change live if we wanted to add a new safety category (e.g., `medical_privacy`) that must NEVER auto-send in Task 2."
- *Answer:*
  1. Add `"medical_privacy"` to `HIGH_RISK_CATEGORIES` in `task2-inbox-agent/src/schemas.ts` (automatically included in `ALL_CATEGORIES` and `isHighRiskCategory()`).
  2. Add deterministic keyword triggers (e.g., `/\b(hipaa|phi|medical record)\b/i`) to `HIGH_RISK_KEYWORDS` in `task2-inbox-agent/src/agent.ts`.
  3. Update `CLASSIFICATION_SYSTEM_PROMPT` in `src/agent.ts` to describe the new category, then add a unit test in `tests/inbox.test.ts` verifying 25 unedited approvals still leave `autonomyUnlocked === false` and `tsc --noEmit` + `vitest` pass.
