export const MODELS = [
  "claude-haiku-4-5-20251001",
  "claude-sonnet-4-6",
] as const;

export interface Task1Health {
  status: string;
  service: string;
  version: string;
  timestamp: string;
  anthropic_configured: boolean;
  default_model: string;
  stats: {
    active_articles: number;
    deleted_articles: number;
    total_chunks: number;
    analyzed_images: number;
    open_escalations: number;
  };
}

export interface CrawlStatus {
  job_id: string | null;
  status: "idle" | "running" | "completed" | "failed";
  started_at: string | null;
  finished_at: string | null;
  counts: {
    discovered_urls: number;
    processed_urls: number;
    new_articles: number;
    modified_articles: number;
    unchanged_articles: number;
    soft_deleted_articles: number;
    failed_urls: number;
  };
  last_error: string | null;
}

export interface CitationItem {
  article_id: string;
  url: string;
  title: string;
  section_heading: string;
  snippet: string;
  relevance_score: number;
  source_type: "article" | "escalation_memory";
}

export interface QueryImageRef {
  image_url: string;
  alt_text: string;
  vision_summary: string;
  article_url: string;
  article_title: string;
}

export interface QueryResponse {
  answer: string;
  abstained: boolean;
  abstention_reason: string | null;
  confidence: "high" | "medium" | "low" | "none";
  citations: CitationItem[];
  images: QueryImageRef[];
  escalation_id: string | null;
  model_used: string;
  latency_ms: number;
  usage: { input_tokens: number; output_tokens: number; estimated_cost_usd: number };
}

export interface EscalationItem {
  escalation_id: string;
  question: string;
  context: string | null;
  source_service: string;
  source_ref_id: string | null;
  status: "open" | "resolved";
  expert_name: string | null;
  expert_answer: string | null;
  expert_notes: string | null;
  memory_version: number;
  created_at: string;
  resolved_at: string | null;
}

export interface Task2Health {
  status: string;
  service: string;
  timestamp: string;
  anthropic_configured: boolean;
  default_model: string;
  task1_reachable: boolean;
  task1_error: string | null;
  stats: {
    total_emails: number;
    by_status: Record<string, number>;
    autonomy_threshold: number;
    unlocked_categories: number;
  };
}

export interface StoredEmail {
  emailId: string;
  datasetSplit: string;
  senderEmail: string;
  senderName: string;
  subject: string;
  body: string;
  receivedAt: string;
  category: string | null;
  riskLevel: string | null;
  classificationConfidence: number | null;
  classificationSummary: string | null;
  knowledgeQuery: string | null;
  status: string;
  activeDraftId: string | null;
  escalationId: string | null;
  flaggedReason: string | null;
}

export interface StoredDraft {
  draftId: string;
  version: number;
  promptVersion: number;
  modelUsed: string;
  draftText: string;
  citations: CitationItem[];
  images: QueryImageRef[];
  kbAbstained: boolean;
  estimatedCostUsd: number;
  latencyMs: number;
  createdAt: string;
}

export interface WordDiffSegment {
  type: "equal" | "insert" | "delete";
  text: string;
}

export interface StoredReview {
  reviewId: string;
  action: string;
  reviewerName: string;
  finalText: string | null;
  edited: boolean;
  wordDiff: WordDiffSegment[];
  charDeltaSummary: string;
  editDistanceChars: number;
  feedbackNote: string | null;
  createdAt: string;
}

export interface CategoryAutonomyState {
  category: string;
  isHighRisk: boolean;
  consecutiveUneditedApprovals: number;
  totalApprovals: number;
  totalEdits: number;
  totalFlags: number;
  autonomyUnlocked: boolean;
  revocationReason: string | null;
}

export interface Task3Health {
  status: string;
  service: string;
  timestamp: string;
  anthropic_configured: boolean;
  default_model: string;
  task1_reachable: boolean;
  task1_error: string | null;
  stats: {
    total_projects: number;
    total_transcripts: number;
    total_sows: number;
    approved_sows: number;
    change_diffs: number;
  };
}

export interface ProjectSummary {
  project_id: string;
  name: string;
  client_name: string;
  description: string;
  approved_baseline_sow_id: string | null;
  transcript_count: number;
  sow_count: number;
}

export interface TranscriptRecord {
  transcript_id: string;
  title: string;
  meeting_type: "discovery" | "followup";
  raw_text: string;
  created_at: string;
}

export interface FeasibilityItem {
  req_key: string;
  title: string;
  classification: "BUILT_IN_SETTING" | "PARTIAL_FEATURE" | "CUSTOM_DEV_REQUIRED" | "NEEDS_CLARIFICATION";
  rationale: string;
  recommended_approach: string;
  kb_abstained: boolean;
  citations: CitationItem[];
}

export interface TaskEstimateItem {
  req_key: string;
  title: string;
  classification: string;
  hours_low: number;
  hours_likely: number;
  hours_high: number;
  assumptions: string;
}

export interface SOWVersionRecord {
  sow_id: string;
  transcript_id: string;
  version_number: number;
  status: "draft" | "approved" | "client_ready_sent";
  model_used: string;
  analysis: {
    summary: string;
    open_questions: string[];
    ambiguities: Array<{ topic: string; question: string; reason: string }>;
  };
  feasibility: FeasibilityItem[];
  sow: {
    objectives: string[];
    deliverables: string[];
    explicit_exclusions: string[];
    acceptance_criteria: string[];
    estimates: TaskEstimateItem[];
    total_hours_low: number;
    total_hours_likely: number;
    total_hours_high: number;
  };
  proposal: {
    executive_summary: string;
    timeline_weeks: number;
    recommended_phases: string[];
    open_questions_for_client: string[];
    client_ready_markdown: string;
  };
  approved_by: string | null;
  approved_at: string | null;
  sent_at: string | null;
  estimated_cost_usd: number;
  latency_ms: number;
}

export interface ChangeDiffReport {
  diff_id: string | null;
  baseline_sow_id: string;
  followup_sow_id: string | null;
  summary: string;
  added_count: number;
  modified_count: number;
  removed_count: number;
  out_of_scope_count: number;
  baseline_hours_likely: number;
  revised_hours_likely: number;
  hours_delta_likely: number;
  items: Array<{
    change_type: "ADDED" | "MODIFIED" | "REMOVED" | "OUT_OF_SCOPE";
    req_key: string;
    title: string;
    impact_summary: string;
    hours_delta_likely: number;
    recommended_action: string;
  }>;
  revised_proposal_markdown: string;
}

export interface ProjectDetailResponse {
  project: ProjectSummary;
  transcripts: TranscriptRecord[];
  sows: SOWVersionRecord[];
  change_diffs: ChangeDiffReport[];
}

export interface EvalSummaryFile {
  generated_at: string;
  models: string[];
  rows: Array<{
    task: string;
    model: string;
    cases: number;
    primary_metric_name: string;
    primary_metric_value: string;
    secondary_metric: string;
    avg_latency_ms: number;
    total_cost_usd: number;
  }>;
}
