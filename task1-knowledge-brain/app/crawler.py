"""Polite rate-limited async crawler with exponential backoff, checkpointing, and incremental sync."""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone

import httpx

from app.chunker import build_article_chunks
from app.config import Settings
from app.db import KnowledgeDatabase, make_article_id
from app.models import SitemapEntry
from app.parser import parse_article_html
from app.retriever import HybridRetriever
from app.sitemap import fetch_sitemap_entries
from app.vision import ScreenshotAnalyzer

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
DEFAULT_USER_AGENT = "AI-Tech-Consultant-KnowledgeBrain/1.0 (+polite-crawler)"


def make_job_id() -> str:
    """Generate a readable timestamped crawl job ID."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")[:19]
    return f"crawl_{stamp}"


class PoliteRateLimiter:
    """Coroutine-safe minimum interval limiter across concurrent crawl workers."""

    def __init__(self, min_delay_seconds: float) -> None:
        self.min_delay_seconds = max(0.0, min_delay_seconds)
        self._lock = asyncio.Lock()
        self._next_allowed_at = 0.0

    async def wait_turn(self) -> None:
        """Sleep if needed so outbound requests remain spaced by min_delay_seconds."""
        if self.min_delay_seconds <= 0:
            return
        async with self._lock:
            now = time.monotonic()
            if now < self._next_allowed_at:
                await asyncio.sleep(self._next_allowed_at - now)
            self._next_allowed_at = time.monotonic() + self.min_delay_seconds


async def fetch_with_backoff(
    client: httpx.AsyncClient,
    url: str,
    *,
    rate_limiter: PoliteRateLimiter,
    headers: dict[str, str] | None = None,
    max_retries: int = 3,
    base_backoff_seconds: float = 0.5,
) -> httpx.Response:
    """Perform an HTTP GET with polite pacing and exponential backoff on transient failures."""
    last_error: Exception | None = None

    for attempt in range(max_retries + 1):
        await rate_limiter.wait_turn()
        try:
            response = await client.get(url, headers=headers or {})
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_error = exc
            if attempt >= max_retries:
                raise
            delay = base_backoff_seconds * (2**attempt) + random.uniform(0.0, 0.1)
            await asyncio.sleep(delay)
            continue

        if response.status_code in RETRYABLE_STATUS_CODES and attempt < max_retries:
            retry_after = response.headers.get("Retry-After")
            if retry_after and retry_after.isdigit():
                delay = float(retry_after)
            else:
                delay = base_backoff_seconds * (2**attempt) + random.uniform(0.0, 0.1)
            await asyncio.sleep(delay)
            continue

        if response.status_code == 304:
            return response

        response.raise_for_status()
        return response

    assert last_error is not None
    raise last_error


class CrawlerEngine:
    """Coordinates sitemap discovery, polite article fetching, and incremental DB syncing."""

    def __init__(
        self,
        db: KnowledgeDatabase,
        settings: Settings,
        *,
        vision_analyzer: ScreenshotAnalyzer | None = None,
        retriever: HybridRetriever | None = None,
        client_factory: Callable[[], httpx.AsyncClient] | None = None,
        base_backoff_seconds: float = 0.5,
    ) -> None:
        self.db = db
        self.settings = settings
        self.vision_analyzer = vision_analyzer
        self.retriever = retriever
        self._client_factory = client_factory
        self._base_backoff_seconds = base_backoff_seconds
        self.rate_limiter = PoliteRateLimiter(settings.crawl_delay_seconds)

    def _build_client(self) -> httpx.AsyncClient:
        if self._client_factory is not None:
            return self._client_factory()
        return httpx.AsyncClient(
            timeout=httpx.Timeout(self.settings.crawl_timeout_seconds),
            follow_redirects=True,
            headers={"User-Agent": DEFAULT_USER_AGENT},
        )

    async def prepare_job(
        self,
        *,
        max_articles: int | None,
        force_reindex: bool,
        resume_job_id: str | None = None,
    ) -> str:
        """Create a new crawl_jobs row (or reuse an existing job_id on resume)."""
        if resume_job_id:
            existing = await self.db.get_crawl_status(resume_job_id)
            if existing.job_id is not None:
                return existing.job_id
        job_id = make_job_id()
        await self.db.create_crawl_job(
            job_id,
            max_articles=max_articles,
            force_reindex=force_reindex,
        )
        return job_id

    async def run_sync(
        self,
        job_id: str,
        *,
        max_articles: int | None = None,
        force_reindex: bool = False,
        analyze_images: bool = True,
        resume_job_id: str | None = None,
    ) -> None:
        """Execute sitemap parsing, bounded/full crawling, checkpointing, and soft-deletion."""
        try:
            async with self._build_client() as client:
                all_entries = await fetch_sitemap_entries(
                    client,
                    self.settings.sitemap_url,
                    articles_only=True,
                )
                target_entries = (
                    all_entries[:max_articles] if max_articles is not None else all_entries
                )
                await self.db.set_job_discovered_urls(job_id, len(target_entries))

                already_done = (
                    await self.db.get_checkpointed_urls(job_id) if resume_job_id else set()
                )
                pending_entries = [e for e in target_entries if e.url not in already_done]

                semaphore = asyncio.Semaphore(self.settings.crawl_concurrency)
                tasks = [
                    asyncio.create_task(
                        self._process_entry(
                            client,
                            semaphore,
                            job_id,
                            entry,
                            force_reindex=force_reindex,
                            analyze_images=analyze_images,
                        )
                    )
                    for entry in pending_entries
                ]
                if tasks:
                    await asyncio.gather(*tasks)

                # Soft-delete only when syncing the complete sitemap so bounded tests are safe.
                soft_deleted = 0
                if max_articles is None:
                    sitemap_urls = {entry.url for entry in all_entries}
                    deleted_ids = await self.db.soft_delete_missing_article_ids(sitemap_urls)
                    soft_deleted = len(deleted_ids)
                    if deleted_ids and self.retriever is not None:
                        await self.retriever.remove_articles(deleted_ids)

                await self.db.finish_crawl_job(
                    job_id,
                    status="completed",
                    soft_deleted_articles=soft_deleted,
                )
        except Exception as exc:  # noqa: BLE001 - persist top-level sync failure cleanly
            await self.db.finish_crawl_job(
                job_id,
                status="failed",
                last_error=f"{type(exc).__name__}: {exc}",
            )

    async def _process_entry(
        self,
        client: httpx.AsyncClient,
        semaphore: asyncio.Semaphore,
        job_id: str,
        entry: SitemapEntry,
        *,
        force_reindex: bool,
        analyze_images: bool,
    ) -> None:
        """Fetch, parse, enrich images, chunk-index, and checkpoint one article URL."""
        async with semaphore:
            try:
                manifest = await self.db.get_article_manifest_by_url(entry.url)
                req_headers: dict[str, str] = {}
                if manifest and manifest["status"] == "active" and not force_reindex:
                    if manifest.get("etag"):
                        req_headers["If-None-Match"] = str(manifest["etag"])
                    if manifest.get("last_modified"):
                        req_headers["If-Modified-Since"] = str(manifest["last_modified"])

                response = await fetch_with_backoff(
                    client,
                    entry.url,
                    rate_limiter=self.rate_limiter,
                    headers=req_headers,
                    max_retries=self.settings.crawl_max_retries,
                    base_backoff_seconds=self._base_backoff_seconds,
                )

                etag = response.headers.get("ETag")
                last_modified = response.headers.get("Last-Modified")

                if response.status_code == 304:
                    await self.db.touch_unchanged_article(
                        entry.url,
                        etag=etag,
                        last_modified=last_modified,
                        sitemap_lastmod=entry.lastmod,
                    )
                    await self.db.record_checkpoint(job_id, entry.url, "unchanged")
                    return

                parsed = parse_article_html(entry.url, response.text)
                needs_index = (
                    manifest is None
                    or manifest["status"] == "deleted"
                    or manifest["content_hash"] != parsed.content_hash
                    or force_reindex
                )
                if needs_index and self.vision_analyzer is not None and parsed.images:
                    enriched_images = await self.vision_analyzer.enrich_images(
                        client,
                        article_title=parsed.title,
                        images=parsed.images,
                        analyze_images=analyze_images,
                    )
                    parsed = replace(parsed, images=enriched_images)

                outcome = await self.db.upsert_article(
                    parsed,
                    etag=etag,
                    last_modified=last_modified,
                    sitemap_lastmod=entry.lastmod,
                    force_reindex=force_reindex,
                )
                if outcome in ("new", "modified") and self.retriever is not None:
                    article_id = make_article_id(parsed.url)
                    chunks = build_article_chunks(
                        article_id=article_id,
                        url=parsed.url,
                        title=parsed.title,
                        sections=parsed.sections,
                        images=parsed.images,
                    )
                    await self.retriever.index_article_chunks(article_id, chunks)

                await self.db.record_checkpoint(job_id, entry.url, outcome)
            except Exception as exc:  # noqa: BLE001 - isolate per-URL failures from batch
                await self.db.record_checkpoint(
                    job_id,
                    entry.url,
                    "failed",
                    error_message=f"{type(exc).__name__}: {exc}",
                )
