import type {
  CategoryAutonomyState,
  CrawlStatus,
  EscalationItem,
  EvalSummaryFile,
  ProjectDetailResponse,
  ProjectSummary,
  QueryResponse,
  SOWVersionRecord,
  StoredDraft,
  StoredEmail,
  StoredReview,
  Task1Health,
  Task2Health,
  Task3Health,
} from "./types";

export const TASK1_URL = "http://localhost:8001";
export const TASK2_URL = "http://localhost:8002";
export const TASK3_URL = "http://localhost:8003";

async function apiJson<T>(url: string, init?: RequestInit): Promise<T> {
  let resp: Response;
  try {
    resp = await fetch(url, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...(init?.headers ?? {}),
      },
    });
  } catch (err) {
    const msg = err instanceof Error ? err.message : String(err);
    throw new Error(`Service unreachable (${url}): ${msg}`);
  }

  const text = await resp.text();
  let parsed: unknown = null;
  if (text.length > 0) {
    try {
      parsed = JSON.parse(text) as unknown;
    } catch {
      throw new Error(`Invalid JSON from ${url} (HTTP ${resp.status})`);
    }
  }

  if (!resp.ok) {
    const errObj = parsed as { error?: { code?: string; message?: string } } | null;
    const detail = errObj?.error?.message
      ? `[${errObj.error.code ?? resp.status}] ${errObj.error.message}`
      : `HTTP ${resp.status}`;
    throw new Error(detail);
  }

  return parsed as T;
}

export const api = {
  // Task 1
  task1Health: () => apiJson<Task1Health>(`${TASK1_URL}/health`),
  crawlStatus: () => apiJson<CrawlStatus>(`${TASK1_URL}/crawl/status`),
  triggerCrawl: (maxArticles: number | null, analyzeImages: boolean) =>
    apiJson<{ job_id: string; status: string }>(`${TASK1_URL}/crawl/sync`, {
      method: "POST",
      body: JSON.stringify({ max_articles: maxArticles, analyze_images: analyzeImages }),
    }),
  queryKnowledge: (question: string, model: string, createEscalationOnAbstain: boolean) =>
    apiJson<QueryResponse>(`${TASK1_URL}/query`, {
      method: "POST",
      body: JSON.stringify({
        question,
        model,
        top_k: 5,
        include_images: true,
        caller_service: "ui",
        create_escalation_on_abstain: createEscalationOnAbstain,
      }),
    }),
  listEscalations: () =>
    apiJson<{ total: number; items: EscalationItem[] }>(`${TASK1_URL}/escalations?status=all`),
  resolveEscalation: (id: string, expertName: string, answer: string, notes: string) =>
    apiJson<{ escalation_id: string; status: string; memory_version: number }>(
      `${TASK1_URL}/escalations/${id}/resolve`,
      {
        method: "POST",
        body: JSON.stringify({ expert_name: expertName, answer, notes: notes || null }),
      }
    ),

  // Task 2
  task2Health: () => apiJson<Task2Health>(`${TASK2_URL}/health`),
  seedEmails: () => apiJson<{ inserted: number; total_dataset_size: number }>(`${TASK2_URL}/emails/seed`, { method: "POST" }),
  listEmails: (params: { status?: string; category?: string } = {}) => {
    const qs = new URLSearchParams();
    if (params.status && params.status !== "all") qs.set("status", params.status);
    if (params.category && params.category !== "all") qs.set("category", params.category);
    qs.set("limit", "100");
    return apiJson<{ total: number; items: StoredEmail[] }>(`${TASK2_URL}/emails?${qs.toString()}`);
  },
  getEmailDetail: (emailId: string) =>
    apiJson<{
      email: StoredEmail;
      drafts: StoredDraft[];
      reviews: StoredReview[];
      autonomy_state: CategoryAutonomyState | null;
    }>(`${TASK2_URL}/emails/${emailId}`),
  processEmail: (emailId: string, model: string) =>
    apiJson<{ email: StoredEmail; draft: StoredDraft; auto_sent: boolean; autonomy_note: string }>(
      `${TASK2_URL}/emails/${emailId}/process`,
      { method: "POST", body: JSON.stringify({ model, auto_send_if_eligible: true }) }
    ),
  reviewEmail: (
    emailId: string,
    payload: {
      action: "approve_send" | "edit_send" | "reject_rewrite" | "escalate" | "flag_sent";
      reviewer_name: string;
      final_text?: string;
      feedback_note?: string;
      model?: string;
    }
  ) =>
    apiJson<{ email: StoredEmail; review: StoredReview; autonomy_state: CategoryAutonomyState }>(
      `${TASK2_URL}/emails/${emailId}/review`,
      { method: "POST", body: JSON.stringify(payload) }
    ),
  listAutonomy: () =>
    apiJson<{ threshold: number; categories: CategoryAutonomyState[] }>(`${TASK2_URL}/autonomy`),
  revokeAutonomy: (category: string, reason: string) =>
    apiJson<{ category_state: CategoryAutonomyState }>(
      `${TASK2_URL}/autonomy/${category}/revoke`,
      { method: "POST", body: JSON.stringify({ reason }) }
    ),

  // Task 3
  task3Health: () => apiJson<Task3Health>(`${TASK3_URL}/health`),
  seedProjects: () =>
    apiJson<{ created_projects: number; created_transcripts: number }>(
      `${TASK3_URL}/transcripts/seed-samples`,
      { method: "POST" }
    ),
  listProjects: () => apiJson<{ total: number; items: ProjectSummary[] }>(`${TASK3_URL}/projects`),
  getProjectDetail: (projectId: string) =>
    apiJson<ProjectDetailResponse>(`${TASK3_URL}/projects/${projectId}`),
  createProject: (name: string, clientName: string, description: string) =>
    apiJson<ProjectSummary>(`${TASK3_URL}/projects`, {
      method: "POST",
      body: JSON.stringify({ name, client_name: clientName, description }),
    }),
  uploadTranscript: (
    projectId: string,
    title: string,
    meetingType: "discovery" | "followup",
    rawText: string
  ) =>
    apiJson(`${TASK3_URL}/projects/${projectId}/transcripts`, {
      method: "POST",
      body: JSON.stringify({ title, meeting_type: meetingType, raw_text: rawText }),
    }),
  processTranscript: (projectId: string, transcriptId: string, model: string) =>
    apiJson<{ sow: SOWVersionRecord }>(`${TASK3_URL}/projects/${projectId}/process`, {
      method: "POST",
      body: JSON.stringify({ transcript_id: transcriptId, model }),
    }),
  approveSow: (projectId: string, sowId: string, approverName: string, notes: string) =>
    apiJson<SOWVersionRecord>(`${TASK3_URL}/projects/${projectId}/sows/${sowId}/approve`, {
      method: "POST",
      body: JSON.stringify({ approver_name: approverName, notes: notes || null }),
    }),
  sendSow: (projectId: string, sowId: string) =>
    apiJson<SOWVersionRecord>(`${TASK3_URL}/projects/${projectId}/sows/${sowId}/send`, {
      method: "POST",
      body: JSON.stringify({}),
    }),

  // Evals static JSON (generated in Phase 6)
  loadEvals: async (): Promise<EvalSummaryFile | null> => {
    try {
      const resp = await fetch("/evals-results.json");
      if (!resp.ok) return null;
      return (await resp.json()) as EvalSummaryFile;
    } catch {
      return null;
    }
  },
};
