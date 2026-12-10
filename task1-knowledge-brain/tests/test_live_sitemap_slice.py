"""Bounded live integration test against the real Brilliant Directories sitemap.

Run explicitly with: RUN_LIVE_TESTS=1 pytest tests/test_live_sitemap_slice.py
Skipped during offline unit runs so CI/sandbox test suites stay deterministic.
"""

from __future__ import annotations

import os
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.main import create_app


@pytest.mark.asyncio
@pytest.mark.skipif(
    os.environ.get("RUN_LIVE_TESTS") != "1",
    reason="Set RUN_LIVE_TESTS=1 to run bounded live Brilliant Directories sitemap test.",
)
async def test_live_brilliant_directories_bounded_slice(tmp_path: Path) -> None:
    settings = Settings(
        service_name="task1-knowledge-brain",
        version="1.0.0",
        host="127.0.0.1",
        port=8001,
        db_path=tmp_path / "live_slice.db",
        sitemap_url="https://support.brilliantdirectories.com/support/sitemap.xml",
        crawl_concurrency=2,
        crawl_delay_seconds=0.4,
        crawl_timeout_seconds=20.0,
        crawl_max_retries=2,
        default_model="claude-haiku-4-5-20251001",
        smart_model="claude-sonnet-4-6",
        anthropic_api_key="",
    )
    app = create_app(settings=settings)

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as api:
            res = await api.post("/crawl/sync?wait=true", json={"max_articles": 3})
            assert res.status_code == 202

            status = (await api.get("/crawl/status")).json()
            assert status["status"] == "completed", f"Live crawl failed: {status}"
            assert status["counts"]["discovered_urls"] == 3
            assert status["counts"]["new_articles"] >= 1
            assert status["counts"]["failed_urls"] == 0

            articles = (await api.get("/articles")).json()
            assert articles["total"] >= 1
            first = articles["items"][0]
            detail = (await api.get(f"/articles/{first['article_id']}")).json()
            assert detail["title"]
            assert len(detail["raw_text"]) > 50
