# AI_LOG.md — Engineering Build Log & AI Collaboration Notes

## Top 5 Most Effective Prompts Used

1. **Contract-First Service Boundary Setup (Phase 0):** Instructed Antigravity to freeze Task 1's HTTP/JSON schema and standard `ErrorEnvelope` in [shared-docs/API_CONTRACT.md](shared-docs/API_CONTRACT.md) and write a zero-dependency `run.py` orchestrator before implementing any AI logic—preventing Python/TypeScript integration drift across Phases 1–5.
2. **Bounded Live Sitemap Verification (Phase 1):** Requested a `RUN_LIVE_TESTS=1` bounded 3-article crawl against `https://support.brilliantdirectories.com/support/sitemap.xml` alongside mocked `httpx.MockTransport` unit tests, validating real Freshdesk XML/HTML behavior without hammering 1,560 pages during CI.
3. **Strict TypeScript + Pure State-Machine Isolation (Phase 3):** Required `"strict": true`, `"noUncheckedIndexedAccess": true`, zero `any`, `zod` runtime boundary validation, and a pure `transitionAutonomyState()` reducer—making the 20-approval unlock/revocation rules trivially testable without database mocks.
4. **4-Agent Schema Separation & Approval Gate (Phase 4):** Split Meeting-to-Scope into 4 single-responsibility Pydantic-validated agents with deterministic `409` approval/baseline gates and role-played Discovery `1A` + Follow-Up `1B` transcripts.
5. **Honest Benchmark Instrumentation (Phase 6):** Required a live API probe before running the 75-case evaluation suite, explicitly prohibiting fabricated metrics when the API key lacked credits and preserving real retrieval/guardrail/gate measurements under a clearly labeled deterministic harness.

---

## Real Issues Caught & Corrected During Verification

1. **Windows UTF-8 BOM Breaking `.env` Parsing (Phase 0):** Initial `run.py --check` reported `ANTHROPIC_KEY : MISSING` even though `.env` had a 106-char key, because a Windows UTF-8 BOM (`\ufeff`) prefixed the first key name. Fixed across `run.py` and service config loaders using `encoding="utf-8-sig"` (and stripping `\uFEFF` in Node).
2. **Freshdesk Breadcrumb Misclassifying Article Category (Phase 1):** Live inspection of `support.brilliantdirectories.com` revealed Freshdesk's final breadcrumb `<a>` tag is the article link itself, causing `category` to duplicate the article title. Updated `_extract_category()` in [parser.py](task1-knowledge-brain/app/parser.py) to skip `/articles/` links, recovering the true folder (`Email Accounts`).
3. **Concurrent Vision Cache Stampede (Phase 2):** `test_vision_cache_deduplicates_images_and_rag_soft_delete` failed (`vision.calls == 2` instead of `1`) because two parallel crawl workers missed SQLite `image_cache` simultaneously. Added per-`image_hash` locking (`_get_hash_lock()`) + double-checked cache lookup in [vision.py](task1-knowledge-brain/app/vision.py).
4. **Offline ChromaDB ONNX Download Stall & Windows Temp Lock (Phases 2 & 6):** ChromaDB's default embedding function attempts an ~80 MB S3 download on fresh machines, and Windows HNSW mmap locks `data_level0.bin` in `TemporaryDirectory`. Defaulted `HybridRetriever` to deterministic `HashedTrigramEmbeddingFunction` (with `TASK1_EMBEDDING_BACKEND=onnx` opt-in) and added `ignore_cleanup_errors=True` in `evals/run_evals.py`.
5. **Rejected Unfunded Live Eval Assumption (Phase 6):** Probing Anthropic returned `400 credit balance is too low`. Rather than simulating "live" scores, we engineered `evals/run_evals.py` to label all deterministic harness rows explicitly and keep `--mode live` ready when credits are topped up.
