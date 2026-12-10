"""Integration tests for polite crawling, incremental sync, checkpoint resume, and API endpoints."""

from __future__ import annotations

import time
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.crawler import PoliteRateLimiter, fetch_with_backoff
from app.main import create_app
from app.retriever import HashedTrigramEmbeddingFunction


def _make_test_settings(tmp_path: Path) -> Settings:
    return Settings(
        service_name="task1-knowledge-brain",
        version="1.0.0",
        host="127.0.0.1",
        port=8001,
        db_path=tmp_path / "knowledge_brain.db",
        sitemap_url="https://mock.bd/support/sitemap.xml",
        crawl_concurrency=2,
        crawl_delay_seconds=0.0,
        crawl_timeout_seconds=5.0,
        crawl_max_retries=2,
        default_model="claude-haiku-4-5-20251001",
        smart_model="claude-sonnet-4-6",
        anthropic_api_key="",
    )


def _article_html(title: str, body_text: str) -> str:
    return f"""<html><body><article>
      <h1 class="heading">{title}</h1>
      <div class="article-body"><p>{body_text}</p></div>
    </article></body></html>"""


@pytest.mark.asyncio
async def test_polite_rate_limiter_enforces_spacing() -> None:
    limiter = PoliteRateLimiter(min_delay_seconds=0.06)
    timestamps: list[float] = []

    async def hit() -> None:
        await limiter.wait_turn()
        timestamps.append(time.monotonic())

    import asyncio

    await asyncio.gather(hit(), hit(), hit())
    timestamps.sort()
    total_span = timestamps[-1] - timestamps[0]
    assert total_span >= 0.10


@pytest.mark.asyncio
async def test_fetch_with_backoff_retries_429_then_succeeds() -> None:
    attempts = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            return httpx.Response(429, headers={"Retry-After": "0"})
        return httpx.Response(200, text="ok")

    limiter = PoliteRateLimiter(0.0)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        resp = await fetch_with_backoff(
            client,
            "https://mock.bd/article",
            rate_limiter=limiter,
            max_retries=3,
            base_backoff_seconds=0.01,
        )
    assert resp.status_code == 200
    assert attempts == 3


@pytest.mark.asyncio
async def test_incremental_sync_304_modify_soft_delete_and_bounded_safety(tmp_path: Path) -> None:
    state = {
        "phase": 1,
        "requests": [],
    }
    url1 = "https://mock.bd/support/solutions/articles/1-one"
    url2 = "https://mock.bd/support/solutions/articles/2-two"
    url3 = "https://mock.bd/support/solutions/articles/3-three"
    url4 = "https://mock.bd/support/solutions/articles/4-four"

    def mock_origin(request: httpx.Request) -> httpx.Response:
        target = str(request.url)
        state["requests"].append((target, request.headers.get("If-None-Match")))

        if target.endswith("sitemap.xml"):
            if state["phase"] in (1, 2):
                urls = [url1, url2, url3]
            else:
                # Phase 3: url3 removed, url4 added
                urls = [url1, url2, url4]
            items = "".join(f"<url><loc>{u}</loc></url>" for u in urls)
            return httpx.Response(
                200,
                text=f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{items}</urlset>',
            )

        if target == url1:
            if request.headers.get("If-None-Match") == '"etag-1"':
                return httpx.Response(304, headers={"ETag": '"etag-1"'})
            return httpx.Response(
                200,
                headers={"ETag": '"etag-1"'},
                text=_article_html("Article One", "Initial body one."),
            )

        if target == url2:
            if state["phase"] < 3:
                return httpx.Response(200, text=_article_html("Article Two", "Original two."))
            return httpx.Response(200, text=_article_html("Article Two", "Updated two content."))

        if target == url3:
            return httpx.Response(200, text=_article_html("Article Three", "Will be deleted."))

        if target == url4:
            return httpx.Response(200, text=_article_html("Article Four", "Brand new four."))

        return httpx.Response(404)

    settings = _make_test_settings(tmp_path)
    app = create_app(
        settings=settings,
        client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(mock_origin)),
        embedding_function=HashedTrigramEmbeddingFunction(),
        base_backoff_seconds=0.01,
    )

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as api:
            # Phase 1: Initial crawl of 3 articles
            r1 = await api.post("/crawl/sync?wait=true", json={"max_articles": None})
            assert r1.status_code == 202
            s1 = (await api.get("/crawl/status")).json()
            assert s1["status"] == "completed"
            assert s1["counts"]["new_articles"] == 3
            assert s1["counts"]["soft_deleted_articles"] == 0

            # Phase 2: Re-sync with no changes (url1 returns 304, url2 & url3 match hash)
            state["phase"] = 2
            await api.post("/crawl/sync?wait=true", json={})
            s2 = (await api.get("/crawl/status")).json()
            assert s2["counts"]["unchanged_articles"] == 3
            assert s2["counts"]["new_articles"] == 0
            assert s2["counts"]["modified_articles"] == 0

            # Bounded slice run MUST NOT soft-delete other articles
            state["phase"] = 3
            await api.post("/crawl/sync?wait=true", json={"max_articles": 1})
            active_after_bounded = (await api.get("/articles?status=active")).json()
            assert active_after_bounded["total"] == 3

            # Phase 3 full sync: url1 unchanged, url2 modified, url3 soft-deleted, url4 new
            await api.post("/crawl/sync?wait=true", json={})
            s3 = (await api.get("/crawl/status")).json()
            assert s3["counts"]["new_articles"] == 1
            assert s3["counts"]["modified_articles"] == 1
            assert s3["counts"]["unchanged_articles"] == 1
            assert s3["counts"]["soft_deleted_articles"] == 1

            active_list = (await api.get("/articles?status=active")).json()
            deleted_list = (await api.get("/articles?status=deleted")).json()
            assert active_list["total"] == 3
            assert deleted_list["total"] == 1
            assert deleted_list["items"][0]["url"] == url3

            # Verify detail endpoint & 404 error envelope
            art_id = active_list["items"][0]["article_id"]
            detail = await api.get(f"/articles/{art_id}")
            assert detail.status_code == 200
            assert detail.json()["article_id"] == art_id

            missing = await api.get("/articles/art_missing999")
            assert missing.status_code == 404
            assert missing.json()["error"]["code"] == "ARTICLE_NOT_FOUND"

            health = (await api.get("/health")).json()
            assert health["stats"]["active_articles"] == 3
            assert health["stats"]["deleted_articles"] == 1


@pytest.mark.asyncio
async def test_checkpoint_resume_skips_completed_urls(tmp_path: Path) -> None:
    url1 = "https://mock.bd/support/solutions/articles/1-done"
    url2 = "https://mock.bd/support/solutions/articles/2-retry"
    fetched_urls: list[str] = []

    def mock_origin(request: httpx.Request) -> httpx.Response:
        target = str(request.url)
        if target.endswith("sitemap.xml"):
            return httpx.Response(
                200,
                text=(
                    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                    f"<url><loc>{url1}</loc></url><url><loc>{url2}</loc></url>"
                    "</urlset>"
                ),
            )
        fetched_urls.append(target)
        return httpx.Response(200, text=_article_html("Resumed", "Body text"))

    settings = _make_test_settings(tmp_path)
    app = create_app(
        settings=settings,
        client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(mock_origin)),
        embedding_function=HashedTrigramEmbeddingFunction(),
        base_backoff_seconds=0.01,
    )

    async with app.router.lifespan_context(app):
        # Seed a partially completed crawl job with url1 done and url2 failed
        db = app.state.db
        job_id = "crawl_partial_001"
        await db.create_crawl_job(job_id, max_articles=None, force_reindex=False, discovered_urls=2)
        await db.record_checkpoint(job_id, url1, "new")
        await db.record_checkpoint(job_id, url2, "failed", error_message="Simulated crash")

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as api:
            res = await api.post(
                "/crawl/sync?wait=true",
                json={"resume_job_id": job_id},
            )
            assert res.status_code == 202
            status = (await api.get(f"/crawl/status?job_id={job_id}")).json()
            assert status["status"] == "completed"
            assert status["counts"]["processed_urls"] == 2
            assert status["counts"]["failed_urls"] == 0
            # Only url2 should have been fetched on resume; url1 was skipped via checkpoint.
            assert fetched_urls == [url2]
