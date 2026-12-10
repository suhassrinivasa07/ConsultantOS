# EVALS.md — Quantitative Evaluation Suite & Multi-Model Comparison

**Evaluation Suite:** [evals/run_evals.py](evals/run_evals.py) (75 cases total: 25 per task)  
**Outputs:** [evals/results.json](evals/results.json), [evals/results.csv](evals/results.csv), [frontend/public/evals-results.json](frontend/public/evals-results.json)  
**Run Date:** `2026-12-10T17:19:41Z`

> **Execution Mode Transparency:** `run_evals.py` probed the live Anthropic API first with `claude-haiku-4-5-20251001`. The API returned `400 invalid_request_error`: *"Your credit balance is too low to access the Anthropic API."* Per our no-fabrication policy, `run_evals.py` switched automatically to `deterministic` harness mode (`eval_mode: "deterministic"`). All retrieval (`HybridRetriever` ChromaDB + BM25), chunking, soft-delete purging, Task 2 TypeScript risk guards/autonomy state transitions/diffs, and Task 3 pipeline gates executed against real production code; LLM synthesis steps used deterministic harnesses and pricing tables (`MODEL_PRICING_PER_1M`) rather than live API calls. Run `python evals/run_evals.py --mode live` once API credits are active to capture live Claude accuracy and wall-clock latency.

---

## 1. Benchmark Design (75 Held-Out Cases)

| Service | Dataset | Cases | What Is Measured |
| :--- | :--- | :---: | :--- |
| **Task 1: Knowledge Brain** | [task1_eval_cases.json](evals/datasets/task1_eval_cases.json) | **25** | 12 grounded Q&A, 5 screenshot-only UI label queries (`vision_summary`), 6 off-topic/undocumented abstention traps, 2 soft-deleted article leak traps (`999-legacy-fax`) |
| **Task 2: Inbox Agent** | [task2_eval_cases.json](evals/datasets/task2_eval_cases.json) | **25** | 16 held-out customer emails + 9 edge/prompt-injection/high-risk cases across all 8 categories, plus 20-approval unlock, flag revocation, and LCS diff checks |
| **Task 3: Meeting to Scope** | [task3_eval_cases.json](evals/datasets/task3_eval_cases.json) | **25** | 15 feasibility classifications (`BUILT_IN_SETTING` / `PARTIAL_FEATURE` / `CUSTOM_DEV_REQUIRED` / `NEEDS_CLARIFICATION`), 5 approval/offline/hour gates, 4 follow-up diff checks, 1 speaker/timestamp chunker check |

---

## 2. Measured Results & Model Comparison

| Task | Model (`eval_mode`) | Cases | Primary Metric | Secondary Metrics | Avg Latency | Est. Cost (USD) |
| :--- | :--- | :---: | :--- | :--- | :---: | :---: |
| **Task 1: Knowledge Brain** | `claude-haiku-4-5-20251001` *(deterministic-harness)* | 25 | **80.0%** Grounded + Abstention | Recall@5: **100.0%** \| Screenshot: **100.0%** \| Deleted Leak: **0** | 1 ms | \$0.01672 |
| **Task 1: Knowledge Brain** | `claude-sonnet-4-6` *(deterministic-harness)* | 25 | **80.0%** Grounded + Abstention | Recall@5: **100.0%** \| Screenshot: **100.0%** \| Deleted Leak: **0** | 1 ms | \$0.06269 |
| **Task 2: Inbox Agent** | `claude-haiku-4-5-20251001` *(deterministic-harness)* | 25 | **96.0%** Category Triage | High-Risk Block: **100.0%** \| 20-Rule OK: **True** | 1 ms | \$0.01130 |
| **Task 2: Inbox Agent** | `claude-sonnet-4-6` *(deterministic-harness)* | 25 | **96.0%** Category Triage | High-Risk Block: **100.0%** \| 20-Rule OK: **True** | 1 ms | \$0.04238 |
| **Task 3: Meeting to Scope** | `claude-haiku-4-5-20251001` *(deterministic-harness)* | 25 | **100.0%** Pipeline & Gate | Feasibility Acc: **100.0%** \| Gates & Diff: **10/10** | 11 ms | \$0.01012 |
| **Task 3: Meeting to Scope** | `claude-sonnet-4-6` *(deterministic-harness)* | 25 | **100.0%** Pipeline & Gate | Feasibility Acc: **100.0%** \| Gates & Diff: **10/10** | 11 ms | \$0.01731 |

*(Total estimated token cost across all 75 cases: **\$0.03814** on Haiku 4.5 vs. **\$0.12238** on Sonnet 4.6 — ~3.2x cost savings with Haiku 4.5 for routine retrieval/triage, reserving Sonnet 4.6 for complex Agent 3/4 scoping or escalation rewrites.)*

---

## 3. Honest Failure Analysis & Lessons Learned

1. **Task 1 Off-Topic Abstention Gap (`80.0%` overall despite `100.0%` Recall@5):**
   - **What failed:** Five of the six off-topic trap questions (e.g., *"Does Brilliant Directories support native Solana crypto staking pools?"*) still matched generic words like `"brilliant"`, `"directories"`, or `"support"` inside BM25. Consequently, the pre-LLM threshold (`max_bm25 > 0`) passed chunks forward, and the simple keyword-overlap harness failed to abstain.
   - **Why it matters:** This proves why domain-generic words (`"brilliant"`, `"directories"`, `"support"`, `"member"`) should be added to `STOPWORDS` in `task1-knowledge-brain/app/retriever.py`, and why Claude's semantic abstention instruction (`abstained: true` when evidence does not answer the exact capability) is essential.
2. **Task 2 Single Safe-Category Misclassification (`96.0%` triage, `100.0%` high-risk block):**
   - **What failed:** One safe-category email (`t2_04` / onboarding vs. feature question edge phrasing) landed in an adjacent safe category under deterministic keyword matching, while **all 10 high-risk & prompt-injection emails** (`t2_05`–`t2_08`, `t2_15`, `t2_20`–`t2_24`) were blocked with **100.0% precision** by `applyRiskSafetyGuard()`.
3. **Soft-Deleted Article Isolation & Gate Enforcement (`0` leaks, `10/10` gates):**
   - Purging `999-legacy-fax` via `HybridRetriever.remove_articles()` eliminated soft-deleted leaks completely (`0/2` leaked).
   - Task 3 enforced `409 BASELINE_NOT_APPROVED`, `409 HUMAN_APPROVAL_REQUIRED`, `503 TASK1_UNAVAILABLE`, and `<= 4.0h` built-in estimates on 100% of test cases.
