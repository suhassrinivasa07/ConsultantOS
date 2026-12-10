"""Pydantic v2 request/response schemas and internal models for Task 1."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field


class ErrorDetail(BaseModel):
    """Structured error body matching shared-docs/API_CONTRACT.md."""

    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorEnvelope(BaseModel):
    """Standard error wrapper returned on 4xx/5xx responses."""

    error: ErrorDetail


class HealthStats(BaseModel):
    """Corpus counts surfaced in GET /health."""

    active_articles: int
    deleted_articles: int
    total_chunks: int
    analyzed_images: int
    open_escalations: int


class HealthResponse(BaseModel):
    """Response schema for GET /health."""

    status: Literal["ok"]
    service: str
    version: str
    timestamp: str
    anthropic_configured: bool
    default_model: str
    stats: HealthStats


class CrawlSyncRequest(BaseModel):
    """Request schema for POST /crawl/sync."""

    max_articles: int | None = Field(default=None, ge=1, le=5000)
    force_reindex: bool = False
    analyze_images: bool = True
    resume_job_id: str | None = None


class CrawlSyncResponse(BaseModel):
    """Response schema for POST /crawl/sync (202 Accepted)."""

    job_id: str
    status: Literal["running", "completed", "failed"]
    message: str


class CrawlCounts(BaseModel):
    """Progress counters for a crawl/sync job."""

    discovered_urls: int = 0
    processed_urls: int = 0
    new_articles: int = 0
    modified_articles: int = 0
    unchanged_articles: int = 0
    soft_deleted_articles: int = 0
    failed_urls: int = 0


class CrawlStatusResponse(BaseModel):
    """Response schema for GET /crawl/status."""

    job_id: str | None = None
    status: Literal["idle", "running", "completed", "failed"]
    started_at: str | None = None
    finished_at: str | None = None
    counts: CrawlCounts = Field(default_factory=CrawlCounts)
    last_error: str | None = None


class ArticleSection(BaseModel):
    """A logical heading + body text section inside a support article."""

    heading: str
    text: str


class ArticleImage(BaseModel):
    """Extracted screenshot metadata linked to its parent article and nearby text."""

    image_url: str
    image_hash: str
    alt_text: str = ""
    surrounding_text: str = ""
    vision_summary: str | None = None


class ArticleSummary(BaseModel):
    """List view metadata for an indexed article."""

    article_id: str
    url: str
    title: str
    category: str | None = None
    status: Literal["active", "deleted"]
    content_hash: str
    image_count: int
    last_crawled_at: str


class ArticleListResponse(BaseModel):
    """Paginated response schema for GET /articles."""

    total: int
    items: list[ArticleSummary]


class ArticleDetailResponse(BaseModel):
    """Detailed view of a single indexed article."""

    article_id: str
    url: str
    title: str
    category: str | None = None
    status: Literal["active", "deleted"]
    content_hash: str
    sections: list[ArticleSection]
    images: list[ArticleImage]
    raw_text: str
    last_crawled_at: str
    deleted_at: str | None = None


@dataclass(frozen=True)
class SitemapEntry:
    """Single URL entry extracted from a sitemap XML document."""

    url: str
    lastmod: str | None = None


@dataclass(frozen=True)
class ParsedArticle:
    """Normalized HTML extraction result before persistence."""

    url: str
    title: str
    category: str | None
    sections: list[ArticleSection] = field(default_factory=list)
    images: list[ArticleImage] = field(default_factory=list)
    raw_text: str = ""
    content_hash: str = ""


class QueryRequest(BaseModel):
    """Request schema for POST /query."""

    question: str = Field(..., min_length=2, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=20)
    model: str | None = None
    include_images: bool = True
    caller_service: str = "ui"
    create_escalation_on_abstain: bool = False


class CitationItem(BaseModel):
    """Verifiable source citation attached to a RAG answer."""

    article_id: str
    url: str
    title: str
    section_heading: str
    snippet: str
    relevance_score: float
    source_type: Literal["article", "escalation_memory"] = "article"


class QueryImageRef(BaseModel):
    """Referenced screenshot metadata returned with a RAG answer."""

    image_url: str
    alt_text: str = ""
    vision_summary: str
    article_url: str
    article_title: str


class TokenUsage(BaseModel):
    """Token consumption and estimated USD cost."""

    input_tokens: int = 0
    output_tokens: int = 0
    estimated_cost_usd: float = 0.0


class QueryResponse(BaseModel):
    """Response schema for POST /query matching shared-docs/API_CONTRACT.md."""

    answer: str
    abstained: bool
    abstention_reason: str | None = None
    confidence: Literal["high", "medium", "low", "none"]
    citations: list[CitationItem] = Field(default_factory=list)
    images: list[QueryImageRef] = Field(default_factory=list)
    escalation_id: str | None = None
    model_used: str
    latency_ms: int
    usage: TokenUsage = Field(default_factory=TokenUsage)


class EscalationCreateRequest(BaseModel):
    """Request schema for POST /escalations."""

    question: str = Field(..., min_length=2, max_length=2000)
    context: str | None = None
    source_service: str = "ui"
    source_ref_id: str | None = None


class EscalationCreateResponse(BaseModel):
    """Response schema for POST /escalations (201 Created)."""

    escalation_id: str
    status: Literal["open"]
    created_at: str


class EscalationResolveRequest(BaseModel):
    """Request schema for POST /escalations/{escalation_id}/resolve."""

    expert_name: str = Field(..., min_length=1, max_length=120)
    answer: str = Field(..., min_length=2, max_length=8000)
    notes: str | None = None


class EscalationResolveResponse(BaseModel):
    """Response schema for POST /escalations/{escalation_id}/resolve."""

    escalation_id: str
    status: Literal["resolved"]
    memory_version: int
    resolved_at: str


class EscalationItem(BaseModel):
    """Full escalation record for GET /escalations."""

    escalation_id: str
    question: str
    context: str | None = None
    source_service: str
    source_ref_id: str | None = None
    status: Literal["open", "resolved"]
    expert_name: str | None = None
    expert_answer: str | None = None
    expert_notes: str | None = None
    memory_version: int = 0
    created_at: str
    resolved_at: str | None = None


class EscalationListResponse(BaseModel):
    """Response schema for GET /escalations."""

    total: int
    items: list[EscalationItem]


@dataclass(frozen=True)
class ArticleChunk:
    """Heading-aware retrieval unit linking article text and associated image URLs."""

    chunk_id: str
    article_id: str
    url: str
    title: str
    section_heading: str
    text: str
    image_urls: list[str] = field(default_factory=list)
    source_type: Literal["article", "escalation_memory"] = "article"
