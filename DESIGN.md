# DESIGN.md — System Architecture & Engineering Rationale

## 1. Business Problem & Product Strategy

Software agencies face severe price compression: implementation work that previously billed at \$2,000 now compresses toward ~\$200 because AI coding tools commoditized boilerplate generation. The true agency bottlenecks are now **operational**:
1. **Fragmented Product Knowledge:** Consultants waste hours hunting through 1,500+ Brilliant Directories support articles and UI screenshots, or quote custom code for settings that already exist natively.
2. **High-Risk Email Triage:** Unverified AI email replies risk hallucinating product steps or auto-sending dangerous responses on refunds, chargebacks, and security incidents.
3. **Scope Creep in Client Calls:** Turning messy multi-speaker discovery and follow-up transcripts into accurate Scopes of Work (SOWs) breaks down when changes aren't diffed against a human-approved baseline.

**AI Tech Consultant** resolves all three with one connected platform governed by strict service boundaries and deterministic human-in-the-loop safety gates.

---

## 2. System Architecture & Strict Service Boundaries

```mermaid
flowchart LR
    UI["Frontend UI (:5173)\nReact + Strict TS + Tailwind"] -->|HTTP/JSON| T1["Task 1: Knowledge Brain (:8001)\nPython FastAPI + SQLite + ChromaDB + BM25"]
    UI -->|HTTP/JSON| T2["Task 2: Inbox Agent (:8002)\nStrict TypeScript + Express + SQLite"]
    UI -->|HTTP/JSON| T3["Task 3: Meeting to Scope (:8003)\nPython FastAPI + 4 Agents + SQLite"]
    T2 -->|HTTP ONLY + zod| T1
    T3 -->|HTTP ONLY + Pydantic| T1
    T1 -->|Polite Crawl + Vision| BD["Brilliant Directories Sitemap\n& Anthropic Claude API"]
    T2 -->|Triage + Draft| CLAUDE["Anthropic Claude API"]
    T3 -->|Agents 1-4| CLAUDE
```

- **Contract-First Isolation:** [shared-docs/API_CONTRACT.md](shared-docs/API_CONTRACT.md) freezes Task 1's REST endpoints and standard `ErrorEnvelope` (`{"error": {"code", "message", "details"}}`). Task 2 validates every Task 1 response at runtime with `zod`; Task 3 validates with Pydantic v2. Zero shared Python imports or cross-service DB reads exist.
- **Single-Command Orchestration:** [run.py](run.py) uses only Python stdlib to load `.env` (`utf-8-sig` for Windows BOM safety), check readiness (`--check`), launch all 4 services concurrently, and propagate clean `SIGINT`/`SIGTERM` shutdown.

---

## 3. Component Design Decisions

### 3.1 Task 1 — Knowledge Brain (`task1-knowledge-brain/`)
- **Polite Checkpointed Crawler (`app/crawler.py`, `app/sitemap.py`):** Supports `<urlset>` and recursive `<sitemapindex>`, pacing outbound requests with `asyncio.Semaphore` + `PoliteRateLimiter`, retrying `429`/`5xx`/timeouts with exponential backoff + jitter, sending `If-None-Match`/`If-Modified-Since` (`304 Not Modified`), and checkpointing per URL in `crawl_checkpoints` so interrupted runs resume without double-counting.
- **Incremental Sync & Soft-Delete Safety:** Articles are hashed (`content_hash`) over normalized sections and image URLs. Full-sitemap syncs (`max_articles=None`) soft-delete missing URLs (`status='deleted'`) and purge their vectors/chunks via `HybridRetriever.remove_articles()`. Bounded test runs (`max_articles` set) never soft-delete unseen articles.
- **Claude Vision Hash Caching (`app/vision.py`):** Screenshots are cached in SQLite `image_cache` by `image_hash`, guarded by per-hash `asyncio.Lock` (`_get_hash_lock`) so concurrent workers never trigger duplicate Vision calls on shared icons/screenshots.
- **Hybrid Retrieval + Safe Abstention (`app/retriever.py`, `app/rag.py`):** Combines `ChromaDB` cosine similarity (defaulting to deterministic offline `HashedTrigramEmbeddingFunction` unless `TASK1_EMBEDDING_BACKEND=onnx` is configured) with `BM25Okapi` via Reciprocal Rank Fusion (`1/(60+rank)`). Pre-LLM thresholds and post-LLM `cited_indices` verification enforce abstention when evidence is missing, optionally opening a Human Escalation whose resolution feeds back into versioned `escalation_memory`.

### 3.2 Task 2 — Inbox Agent (`task2-inbox-agent/`)
- **Strict TypeScript + Runtime `zod`:** `"strict": true` and `"noUncheckedIndexedAccess": true` eliminate unchecked null/undefined paths.
- **Exact Word/Char Diffing (`src/diff.ts`):** LCS word diffing (`equal`/`insert`/`delete`) and Levenshtein character edit distance record exact human effort and drive `prompt_versions` feedback updates.
- **20-Consecutive-Unedited-Approval Autonomy Engine (`src/autonomy.ts`):** Safe categories (`billing_info`, `technical_setup`, `feature_question`, `onboarding`) unlock auto-send only at `20/20` consecutive unedited approvals **and** low/medium risk **and** `kbAbstained === false`. Any edit, rejection, or post-send quality flag immediately revokes autonomy (`0/20`). High-risk categories (`refund_request`, `legal_dispute`, `account_security`, `severe_complaint`) are permanently blocked, backed by `applyRiskSafetyGuard()`.

### 3.3 Task 3 — Meeting to Scope (`task3-meeting-to-scope/`)
- **4 Single-Responsibility Agents (`app/agents.py`):**
  1. *Agent 1 (Transcript Analyst):* Splits speaker/timestamp transcripts (`chunk_transcript`) and extracts requirements, ambiguities, and open questions.
  2. *Agent 2 (Product Feasibility):* Calls Task 1 `POST /query` per requirement; an anti-abstention guard forbids marking an abstained item `BUILT_IN_SETTING`.
  3. *Agent 3 (Scope & Estimation):* Produces SOW objectives/deliverables/exclusions/acceptance criteria and `low`/`likely`/`high` hours, keeping native settings (`0.5–3h`) lean.
  4. *Agent 4 (Proposal & Baseline Diff):* Generates client-ready markdown and, on follow-up transcripts, diffs against the human-approved baseline into `ADDED`, `MODIFIED`, `REMOVED`, and `OUT_OF_SCOPE` items.
- **Human Approval Gate (`app/main.py`):** Blocks premature `client_ready_sent` (`409 HUMAN_APPROVAL_REQUIRED`) and unbaselined follow-ups (`409 BASELINE_NOT_APPROVED`) until explicit sign-off.

---

## 4. Features Chosen vs. Intentionally Dropped

| Decision | Chosen Approach | Dropped / Deferred & Why |
| :--- | :--- | :--- |
| **Embeddings** | Local `HashedTrigramEmbeddingFunction` + `BM25Okapi` (with optional `onnx` toggle) | Calling external embedding APIs or downloading 2 GB PyTorch `sentence-transformers` at startup; keeps indexing offline, zero-cost, and deterministic. |
| **Persistence** | Per-service SQLite WAL DBs + local ChromaDB | Managed Postgres/Pinecone cluster; overkill for local single-command startup while preserving strict service DB isolation. |
| **Model Routing** | `claude-haiku-4-5-20251001` default + `claude-sonnet-4-6` configurable per request | Hardcoding a single expensive model; Haiku cuts estimated eval token cost ~3.2x (`$0.038` vs `$0.122`) while reserving Sonnet for complex scoping/rewrites. |

---

## 5. Failure Modes, Security & Next Steps

- **Failure Modes Handled:** Task 1 offline -> Tasks 2 & 3 `/health` degrade gracefully (`task1_reachable: false`) and processing endpoints fail closed (`503 TASK1_UNAVAILABLE`); missing API key -> `503 LLM_NOT_CONFIGURED`; malformed upstream JSON -> `502 TASK1_CONTRACT_ERROR`.
- **Prompt-Injection Defense:** External web pages, screenshot text, customer emails, and meeting transcripts are explicitly demarcated as untrusted data in system prompts, paired with deterministic regex/code safety guards (`applyRiskSafetyGuard`, `evaluateAutoSendEligibility`, Agent 2 abstention clamp).
- **Next Steps:** Fund Anthropic API credits and run `python evals/run_evals.py --mode live` + `POST /crawl/sync` across all 1,560 live Brilliant Directories articles; add domain stopwords (`brilliant`, `directories`, `support`) to BM25 tokenization to tighten off-topic abstentions.
