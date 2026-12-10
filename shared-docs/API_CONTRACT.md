# Shared API Contract — AI Tech Consultant

**Version:** `1.0.0` (Phase 0 Freeze)  
**Architecture Rule:** Services communicate **exclusively over HTTP/JSON**. Task 2 (TypeScript) and Task 3 (Python) MUST NEVER import Task 1 modules or read Task 1's SQLite/ChromaDB files directly.

---

## 1. Service Topology & Ports

| Service | Language | Default Base URL | Responsibility |
| :--- | :--- | :--- | :--- |
| **Task 1: Knowledge Brain** | Python 3.11+ (FastAPI) | `http://localhost:8001` | Sitemap crawling, multimodal image extraction, hybrid RAG, citations, human escalations |
| **Task 2: Inbox Agent** | Strict TypeScript (Node) | `http://localhost:8002` | Email triage, grounded drafting via Task 1 API, diff tracking, 20-approval autonomy |
| **Task 3: Meeting to Scope** | Python 3.11+ (FastAPI) | `http://localhost:8003` | Multi-agent transcript analysis, Task 1 feasibility checks, SOW, baseline diffing |
| **Frontend UI** | React + Vite + TS | `http://localhost:5173` | Unified operational workspace across Tasks 1, 2, 3, and System Evals |

---

## 2. Standard Conventions

- **Content-Type:** `application/json; charset=utf-8`
- **Timestamps:** ISO-8601 UTC strings (e.g., `2026-12-10T14:30:00Z`)
- **IDs:** UUID v4 strings or deterministic prefixed IDs (e.g., `esc_...`, `art_...`)
- **Standard Error Envelope** (for all `4xx`/`5xx` responses across all services):

```json
{
  "error": {
    "code": "SERVICE_UNAVAILABLE",
    "message": "Human-readable explanation of what failed.",
    "details": {}
  }
}
```

---

## 3. Task 1 REST API Contract (`http://localhost:8001`)

Task 1 exposes interactive OpenAPI docs at `/docs` and `/openapi.json`.

### 3.1 `GET /health`
Returns service readiness, storage connectivity, active model configuration, and corpus statistics.

**Response `200 OK`:**
```json
{
  "status": "ok",
  "service": "task1-knowledge-brain",
  "version": "1.0.0",
  "timestamp": "2026-12-10T14:30:00Z",
  "anthropic_configured": true,
  "default_model": "claude-haiku-4-5-20251001",
  "stats": {
    "active_articles": 142,
    "deleted_articles": 3,
    "total_chunks": 890,
    "analyzed_images": 210,
    "open_escalations": 2
  }
}
```

---

### 3.2 `POST /crawl/sync`
Triggers a polite, checkpointed sitemap crawl and daily incremental synchronization (discovering new, modified, and removed articles).

**Request Body:**
```json
{
  "max_articles": 25,
  "force_reindex": false,
  "analyze_images": true
}
```
- `max_articles` (`integer | null`, optional): Bounds how many articles to process in this run (useful for smoke tests/evals; `null` crawls the full sitemap).
- `force_reindex` (`boolean`, default `false`): Re-parses and re-indexes even if content hash is unchanged.
- `analyze_images` (`boolean`, default `true`): Uses Claude Vision to extract UI labels/steps for uncached image hashes.

**Response `202 Accepted`:**
```json
{
  "job_id": "crawl_20261210_143000",
  "status": "running",
  "message": "Incremental sync started."
}
```

---

### 3.3 `GET /crawl/status`
Returns the state of the latest or active crawl/sync job.

**Response `200 OK`:**
```json
{
  "job_id": "crawl_20261210_143000",
  "status": "completed",
  "started_at": "2026-12-10T14:30:00Z",
  "finished_at": "2026-12-10T14:32:15Z",
  "counts": {
    "discovered_urls": 25,
    "new_articles": 20,
    "modified_articles": 3,
    "unchanged_articles": 2,
    "soft_deleted_articles": 0,
    "failed_urls": 0
  },
  "last_error": null
}
```

---

### 3.4 `GET /articles`
Lists indexed articles with optional filtering. Soft-deleted articles are excluded by default unless `status=deleted` or `status=all`.

**Query Parameters:**
- `status`: `"active" | "deleted" | "all"` (default `"active"`)
- `q`: optional substring filter on title/URL
- `limit`: integer (default `50`, max `200`)
- `offset`: integer (default `0`)

**Response `200 OK`:**
```json
{
  "total": 142,
  "items": [
    {
      "article_id": "art_a1b2c3d4",
      "url": "https://support.brilliantdirectories.com/support/solutions/articles/...",
      "title": "How to Configure Member Profile Tabs",
      "category": "Member Management",
      "status": "active",
      "content_hash": "sha256:...",
      "image_count": 4,
      "last_crawled_at": "2026-12-10T14:31:00Z"
    }
  ]
}
```

---

### 3.5 `GET /articles/{article_id}`
Retrieves full structured article metadata, section hierarchy, cleaned text, and extracted screenshot analyses.

**Response `200 OK`:**
```json
{
  "article_id": "art_a1b2c3d4",
  "url": "https://support.brilliantdirectories.com/support/solutions/articles/...",
  "title": "How to Configure Member Profile Tabs",
  "category": "Member Management",
  "status": "active",
  "sections": [
    {
      "heading": "Navigating to Profile Settings",
      "text": "Go to Settings > Design Settings..."
    }
  ],
  "images": [
    {
      "image_url": "https://...",
      "image_hash": "sha256:...",
      "alt_text": "Profile Tab Settings",
      "vision_summary": "Admin sidebar highlighting Settings -> Design Settings -> Profile Page Layout tab."
    }
  ],
  "last_crawled_at": "2026-12-10T14:31:00Z"
}
```

---

### 3.6 `POST /query`
Primary grounded RAG endpoint used by the Knowledge Brain UI, Task 2 (Inbox Agent), and Task 3 (Meeting-to-Scope).

**Request Body:**
```json
{
  "question": "Can members hide their phone number on public profile pages?",
  "top_k": 5,
  "model": null,
  "include_images": true,
  "caller_service": "task2-inbox-agent",
  "create_escalation_on_abstain": false
}
```
- `model` (`string | null`): Optional Claude model ID override (e.g., `claude-haiku-4-5-20251001` or `claude-sonnet-4-6`); defaults to server `CLAUDE_DEFAULT_MODEL`.
- `caller_service` (`string`): Audit identifier (`"ui"`, `"task2-inbox-agent"`, `"task3-meeting-to-scope"`, `"eval"`).
- `create_escalation_on_abstain` (`boolean`, default `false`): If `true` and evidence is insufficient, Task 1 automatically opens an escalation record.

**Response `200 OK`:**
```json
{
  "answer": "Yes. You can hide member phone numbers via...",
  "abstained": false,
  "abstention_reason": null,
  "confidence": "high",
  "citations": [
    {
      "article_id": "art_a1b2c3d4",
      "url": "https://support.brilliantdirectories.com/support/solutions/articles/...",
      "title": "How to Hide Member Contact Details",
      "section_heading": "Form Manager Field Visibility",
      "snippet": "Uncheck 'Display on Public Profile' for the phone_number field...",
      "relevance_score": 0.89,
      "source_type": "article"
    }
  ],
  "images": [
    {
      "image_url": "https://...",
      "alt_text": "Form Manager visibility toggle",
      "vision_summary": "Screenshot showing the 'Show on Profile' checkbox unchecked.",
      "article_url": "https://support.brilliantdirectories.com/support/solutions/articles/...",
      "article_title": "How to Hide Member Contact Details"
    }
  ],
  "escalation_id": null,
  "model_used": "claude-haiku-4-5-20251001",
  "latency_ms": 842,
  "usage": {
    "input_tokens": 1450,
    "output_tokens": 185,
    "estimated_cost_usd": 0.0019
  }
}
```

**Abstention Behavior:**  
When retrieved chunks do not contain verifiable evidence for the question (or only soft-deleted articles match), Task 1 MUST return `abstained: true`, `confidence: "none"`, an explicit `abstention_reason`, empty or low-confidence `citations`, and a clear statement that the documentation does not verify the answer.

---

### 3.7 Human Escalation Endpoints

- **`POST /escalations`**: Create an escalation task.
  - Request: `{ "question": string, "context": string | null, "source_service": string, "source_ref_id": string | null }`
  - Response `201 Created`: `{ "escalation_id": "esc_...", "status": "open", "created_at": "..." }`
- **`GET /escalations`**: List escalations (`?status=open|resolved|all`).
- **`POST /escalations/{escalation_id}/resolve`**: Human expert resolves an escalation and writes the verified answer back into Task 1's versioned knowledge memory.
  - Request: `{ "expert_name": string, "answer": string, "notes": string | null }`
  - Response `200 OK`: `{ "escalation_id": "esc_...", "status": "resolved", "memory_version": 1, "resolved_at": "..." }`

---

## 4. Task 2 REST API Contract (`http://localhost:8002`)

Task 2 communicates with Task 1 **exclusively via HTTP** using `TASK1_API_URL` (`zod`-validated).

- **`GET /health`**: Returns `{ status: "ok", service: "task2-inbox-agent", task1_reachable, task1_error, stats: { total_emails, by_status, autonomy_threshold, unlocked_categories }, timestamp }`.
- **`POST /emails/seed`**: Seeds the 56-email dataset (`?split=dev|held_out|all`). Idempotent via `external_id`.
- **`POST /emails/ingest`**: Ingests `{ emails: [...], auto_process?: boolean }`.
- **`GET /emails`**: Lists emails (`?status=&category=&risk_level=&split=&q=&limit=&offset=`).
- **`GET /emails/:emailId`**: Returns `{ email, drafts, reviews, autonomy_state }`.
- **`POST /emails/:emailId/process`**: Classifies intent + risk, queries Task 1 `POST /query`, generates grounded draft, and auto-sends ONLY if `autonomy_unlocked` (`20/20`), low/medium risk, non-high-risk category, and Task 1 did not abstain.
- **`POST /emails/:emailId/review`**: Executes human review action `{ action: "approve_send" | "edit_send" | "reject_rewrite" | "escalate" | "flag_sent", reviewer_name, final_text?, feedback_note?, save_feedback_prompt?, model? }`, storing exact word/char diffs, prompt versions, Task 1 escalations, and autonomy transitions.
- **`GET /autonomy`**: Returns `{ threshold: 20, categories: [...] }`.
- **`POST /autonomy/:category/revoke`**: Manually revokes autonomous sending for a category `{ reason }`.
- **`GET /prompts`**: Lists versioned drafting system prompts and human feedback guidelines.

---

## 5. Task 3 REST API Contract (`http://localhost:8003`)

Task 3 communicates with Task 1 **exclusively via HTTP** (`TASK1_API_URL`) and exposes OpenAPI docs at `/docs`.

- **`GET /health`**: Returns `{ status: "ok", service: "task3-meeting-to-scope", task1_reachable, task1_error, stats: { total_projects, total_transcripts, total_sows, approved_sows, change_diffs }, timestamp }`.
- **`POST /transcripts/seed-samples`**: Seeds the 3 sample projects and 4 role-played meeting transcripts (idempotent).
- **`GET /projects`** & **`POST /projects`**: List or create client projects.
- **`GET /projects/{project_id}`**: Returns `{ project, transcripts, sows, change_diffs }`.
- **`POST /projects/{project_id}/transcripts`**: Uploads `{ title, meeting_type: "discovery" | "followup", raw_text }`, chunking speakers/timestamps automatically.
- **`POST /projects/{project_id}/process`**: Executes the 4-agent pipeline (`{ transcript_id, model? }`) -> Agent 1 (Transcript Analyst) -> Agent 2 (Product Feasibility via Task 1 `POST /query`) -> Agent 3 (SOW + low/likely/high hour estimates) -> Agent 4 (Proposal + baseline Change Diff if `followup`). Rejects `followup` with `409 BASELINE_NOT_APPROVED` if no human-approved baseline SOW exists.
- **`POST /projects/{project_id}/sows/{sow_id}/approve`**: Human Approval Gate (`{ approver_name, notes? }`), locking the SOW as `approved` and updating `approved_baseline_sow_id`.
- **`POST /projects/{project_id}/sows/{sow_id}/send`**: Marks SOW `client_ready_sent`. Rejects `draft` SOWs with `409 HUMAN_APPROVAL_REQUIRED`.
