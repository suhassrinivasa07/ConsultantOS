import { z } from "zod";

export const SAFE_CATEGORIES = [
  "billing_info",
  "technical_setup",
  "feature_question",
  "onboarding",
] as const;

export const HIGH_RISK_CATEGORIES = [
  "refund_request",
  "legal_dispute",
  "account_security",
  "severe_complaint",
] as const;

export const ALL_CATEGORIES = [
  ...SAFE_CATEGORIES,
  ...HIGH_RISK_CATEGORIES,
] as const;

export type EmailCategory = (typeof ALL_CATEGORIES)[number];
export type RiskLevel = "low" | "medium" | "high" | "critical";
export type DatasetSplit = "dev" | "held_out" | "live";
export type EmailStatus =
  | "new"
  | "drafted"
  | "approved_sent"
  | "edited_sent"
  | "auto_sent"
  | "rejected"
  | "escalated"
  | "flagged";

export type ReviewAction =
  | "approve_send"
  | "edit_send"
  | "auto_send"
  | "reject_rewrite"
  | "escalate"
  | "flag_sent";

export const EmailCategorySchema = z.enum(ALL_CATEGORIES);
export const RiskLevelSchema = z.enum(["low", "medium", "high", "critical"]);

// ---------------------------------------------------------------------------
// Task 1 HTTP API Contracts (Strict Zod Validation)
// ---------------------------------------------------------------------------

export const Task1HealthSchema = z.object({
  status: z.literal("ok"),
  service: z.string(),
  version: z.string(),
  timestamp: z.string(),
  anthropic_configured: z.boolean(),
  default_model: z.string(),
  stats: z.object({
    active_articles: z.number(),
    deleted_articles: z.number(),
    total_chunks: z.number(),
    analyzed_images: z.number(),
    open_escalations: z.number(),
  }),
});

export const Task1CitationSchema = z.object({
  article_id: z.string(),
  url: z.string(),
  title: z.string(),
  section_heading: z.string(),
  snippet: z.string(),
  relevance_score: z.number(),
  source_type: z.enum(["article", "escalation_memory"]),
});

export const Task1ImageRefSchema = z.object({
  image_url: z.string(),
  alt_text: z.string(),
  vision_summary: z.string(),
  article_url: z.string(),
  article_title: z.string(),
});

export const Task1QueryResponseSchema = z.object({
  answer: z.string(),
  abstained: z.boolean(),
  abstention_reason: z.string().nullable(),
  confidence: z.enum(["high", "medium", "low", "none"]),
  citations: z.array(Task1CitationSchema),
  images: z.array(Task1ImageRefSchema),
  escalation_id: z.string().nullable(),
  model_used: z.string(),
  latency_ms: z.number(),
  usage: z.object({
    input_tokens: z.number(),
    output_tokens: z.number(),
    estimated_cost_usd: z.number(),
  }),
});

export const Task1EscalationCreateResponseSchema = z.object({
  escalation_id: z.string(),
  status: z.literal("open"),
  created_at: z.string(),
});

export const Task1ErrorEnvelopeSchema = z.object({
  error: z.object({
    code: z.string(),
    message: z.string(),
    details: z.record(z.unknown()).optional(),
  }),
});

export type Task1Health = z.infer<typeof Task1HealthSchema>;
export type Task1Citation = z.infer<typeof Task1CitationSchema>;
export type Task1ImageRef = z.infer<typeof Task1ImageRefSchema>;
export type Task1QueryResponse = z.infer<typeof Task1QueryResponseSchema>;
export type Task1EscalationCreateResponse = z.infer<
  typeof Task1EscalationCreateResponseSchema
>;

// ---------------------------------------------------------------------------
// Claude Structured Outputs (Classification & Drafting)
// ---------------------------------------------------------------------------

export const ClassificationOutputSchema = z.object({
  category: EmailCategorySchema,
  risk_level: RiskLevelSchema,
  confidence: z.number().min(0).max(1),
  summary: z.string().min(3),
  knowledge_query: z.string().min(2),
  requires_escalation: z.boolean().default(false),
});

export const DraftOutputSchema = z.object({
  reply_text: z.string().min(10),
  tone: z.enum(["helpful", "empathetic", "cautious_escalation"]),
  used_citation_urls: z.array(z.string()).default([]),
});

export type ClassificationOutput = z.infer<typeof ClassificationOutputSchema>;
export type DraftOutput = z.infer<typeof DraftOutputSchema>;

// ---------------------------------------------------------------------------
// Task 2 HTTP Request Schemas
// ---------------------------------------------------------------------------

export const IngestEmailItemSchema = z.object({
  external_id: z.string().min(1).optional(),
  sender_email: z.string().email(),
  sender_name: z.string().min(1).default("Customer"),
  subject: z.string().min(1).max(300),
  body: z.string().min(1).max(20000),
  received_at: z.string().optional(),
  dataset_split: z.enum(["dev", "held_out", "live"]).default("live"),
});

export const IngestRequestSchema = z.object({
  emails: z.array(IngestEmailItemSchema).min(1).max(100),
  auto_process: z.boolean().default(false),
});

export const ProcessEmailRequestSchema = z.object({
  model: z.string().min(1).optional(),
  auto_send_if_eligible: z.boolean().default(true),
  feedback_note: z.string().max(2000).optional(),
});

export const ReviewEmailRequestSchema = z.object({
  action: z.enum([
    "approve_send",
    "edit_send",
    "reject_rewrite",
    "escalate",
    "flag_sent",
  ]),
  reviewer_name: z.string().min(1).max(120).default("Agency Reviewer"),
  final_text: z.string().max(20000).optional(),
  feedback_note: z.string().max(2000).optional(),
  save_feedback_prompt: z.boolean().default(true),
  model: z.string().min(1).optional(),
});

export const RevokeAutonomyRequestSchema = z.object({
  reason: z.string().min(3).max(500),
});

export type IngestEmailItem = z.infer<typeof IngestEmailItemSchema>;
