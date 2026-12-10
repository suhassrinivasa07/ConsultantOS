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
