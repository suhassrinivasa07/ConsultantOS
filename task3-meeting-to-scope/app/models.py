"""Pydantic v2 contracts for Task 3 multi-agent pipeline, API, and Task 1 HTTP client."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

FeasibilityClassification = Literal[
    "BUILT_IN_SETTING",
    "PARTIAL_FEATURE",
    "CUSTOM_DEV_REQUIRED",
    "NEEDS_CLARIFICATION",
]

MeetingType = Literal["discovery", "followup"]
SOWStatus = Literal["draft", "approved", "client_ready_sent"]
ChangeType = Literal["ADDED", "MODIFIED", "REMOVED", "OUT_OF_SCOPE"]


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorEnvelope(BaseModel):
    error: ErrorDetail


# ---------------------------------------------------------------------------
# Task 1 HTTP Response Contracts
# ---------------------------------------------------------------------------

class Task1Citation(BaseModel):
    article_id: str
    url: str
    title: str
    section_heading: str
    snippet: str
    relevance_score: float
    source_type: Literal["article", "escalation_memory"]


class Task1ImageRef(BaseModel):
    image_url: str
    alt_text: str = ""
    vision_summary: str
    article_url: str
    article_title: str


class Task1Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0


class Task1QueryResponse(BaseModel):
    answer: str
    abstained: bool
    abstention_reason: str | None = None
    confidence: Literal["high", "medium", "low", "none"]
    citations: list[Task1Citation] = Field(default_factory=list)
    images: list[Task1ImageRef] = Field(default_factory=list)
    escalation_id: str | None = None
    model_used: str
    latency_ms: int
    usage: Task1Usage = Field(default_factory=Task1Usage)


class Task1HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    version: str
    timestamp: str


# ---------------------------------------------------------------------------
# Multi-Agent Pipeline Schemas (Agents 1-4)
# ---------------------------------------------------------------------------

class TranscriptChunk(BaseModel):
    chunk_index: int
    speakers: list[str]
    timestamp_start: str | None = None
    timestamp_end: str | None = None
    text: str


class ExtractedRequirement(BaseModel):
    req_key: str = Field(..., min_length=2)
    title: str = Field(..., min_length=2)
    description: str = Field(..., min_length=3)
    speaker: str = "Client"
    timestamp_ref: str | None = None
    priority: Literal["must_have", "should_have", "nice_to_have"] = "must_have"


class AmbiguityItem(BaseModel):
    topic: str
    question: str
    reason: str


class TranscriptAnalysisOutput(BaseModel):
    summary: str
    requirements: list[ExtractedRequirement]
    ambiguities: list[AmbiguityItem] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)


class FeasibilityClassificationLLM(BaseModel):
    classification: FeasibilityClassification
    rationale: str
    recommended_approach: str


class FeasibilityItem(BaseModel):
    req_key: str
    title: str
    classification: FeasibilityClassification
    rationale: str
    recommended_approach: str
    kb_query: str
    kb_abstained: bool
    citations: list[Task1Citation] = Field(default_factory=list)


class TaskEstimateItem(BaseModel):
    req_key: str
    title: str
    classification: FeasibilityClassification
    hours_low: float = Field(..., ge=0)
    hours_likely: float = Field(..., ge=0)
    hours_high: float = Field(..., ge=0)
    assumptions: str


class ScopeOfWorkDoc(BaseModel):
    objectives: list[str]
    deliverables: list[str]
    explicit_exclusions: list[str]
    acceptance_criteria: list[str]
    estimates: list[TaskEstimateItem]
    total_hours_low: float = 0.0
    total_hours_likely: float = 0.0
    total_hours_high: float = 0.0


class ProposalDoc(BaseModel):
    executive_summary: str
    timeline_weeks: int = Field(..., ge=1)
    recommended_phases: list[str]
    open_questions_for_client: list[str] = Field(default_factory=list)
    client_ready_markdown: str


class ChangeDiffItem(BaseModel):
    change_type: ChangeType
    req_key: str
    title: str
    impact_summary: str
    hours_delta_likely: float = 0.0
    recommended_action: str


class ChangeDiffReport(BaseModel):
    diff_id: str | None = None
    baseline_sow_id: str
    followup_sow_id: str | None = None
    summary: str
    added_count: int = 0
    modified_count: int = 0
    removed_count: int = 0
    out_of_scope_count: int = 0
    baseline_hours_likely: float = 0.0
    revised_hours_likely: float = 0.0
    hours_delta_likely: float = 0.0
    items: list[ChangeDiffItem] = Field(default_factory=list)
    revised_proposal_markdown: str


# ---------------------------------------------------------------------------
# HTTP Request / Response Models
# ---------------------------------------------------------------------------

class HealthStats(BaseModel):
    total_projects: int
    total_transcripts: int
    total_sows: int
    approved_sows: int
    change_diffs: int


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    version: str
    timestamp: str
    anthropic_configured: bool
    default_model: str
    task1_api_url: str
    task1_reachable: bool
    task1_error: str | None = None
    stats: HealthStats


class CreateProjectRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=200)
    client_name: str = Field(..., min_length=2, max_length=200)
    description: str = ""


class UploadTranscriptRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=200)
    meeting_type: MeetingType
    raw_text: str = Field(..., min_length=20)


class ProcessTranscriptRequest(BaseModel):
    transcript_id: str
    model: str | None = None


class ApproveSOWRequest(BaseModel):
    approver_name: str = Field(..., min_length=1, max_length=120)
    notes: str | None = None


class MarkSentRequest(BaseModel):
    recipient_email: str | None = None
    notes: str | None = None


class TranscriptRecord(BaseModel):
    transcript_id: str
    project_id: str
    title: str
    meeting_type: MeetingType
    raw_text: str
    chunks: list[TranscriptChunk]
    created_at: str


class SOWVersionRecord(BaseModel):
    sow_id: str
    project_id: str
    transcript_id: str
    version_number: int
    status: SOWStatus
    model_used: str
    analysis: TranscriptAnalysisOutput
    feasibility: list[FeasibilityItem]
    sow: ScopeOfWorkDoc
    proposal: ProposalDoc
    approved_by: str | None = None
    approved_at: str | None = None
    approval_notes: str | None = None
    sent_at: str | None = None
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    estimated_cost_usd: float = 0.0
    latency_ms: int = 0
    created_at: str


class ProjectSummary(BaseModel):
    project_id: str
    name: str
    client_name: str
    description: str
    approved_baseline_sow_id: str | None = None
    transcript_count: int = 0
    sow_count: int = 0
    created_at: str
    updated_at: str


class ProjectListResponse(BaseModel):
    total: int
    items: list[ProjectSummary]


class ProjectDetailResponse(BaseModel):
    project: ProjectSummary
    transcripts: list[TranscriptRecord]
    sows: list[SOWVersionRecord]
    change_diffs: list[ChangeDiffReport]


class ProcessPipelineResponse(BaseModel):
    project_id: str
    sow: SOWVersionRecord
    change_diff: ChangeDiffReport | None = None
    pipeline_steps: list[dict[str, str]]
