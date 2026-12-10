"""Unit tests for sitemap XML parsing and HTML article extraction."""

from __future__ import annotations

import httpx
import pytest

from app.parser import parse_article_html
from app.sitemap import fetch_sitemap_entries, parse_sitemap_xml


def test_parse_urlset_and_sitemapindex() -> None:
    index_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <sitemap><loc>https://example.com/support/sitemap-articles.xml</loc></sitemap>
    </sitemapindex>
    """
    children, entries = parse_sitemap_xml(index_xml)
    assert children == ["https://example.com/support/sitemap-articles.xml"]
    assert entries == []

    urlset_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url>
        <loc>https://example.com/support/solutions/articles/100-setup</loc>
        <lastmod>2026-11-01</lastmod>
      </url>
      <url>
        <loc>https://example.com/support/solutions/folders/99-general</loc>
      </url>
    </urlset>
    """
    children2, entries2 = parse_sitemap_xml(urlset_xml)
    assert children2 == []
    assert len(entries2) == 2
    assert entries2[0].url.endswith("/100-setup")
    assert entries2[0].lastmod == "2026-11-01"


@pytest.mark.asyncio
async def test_fetch_sitemap_entries_nested_and_filtered() -> None:
    sitemap_index = """<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <sitemap><loc>https://mock.local/support/sub1.xml</loc></sitemap>
    </sitemapindex>"""
    sub1 = """<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
      <url><loc>https://mock.local/support/solutions/articles/1-alpha</loc></url>
      <url><loc>https://mock.local/support/solutions/folders/10-folder</loc></url>
      <url><loc>https://mock.local/support/solutions/articles/1-alpha</loc></url>
    </urlset>"""

    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == "https://mock.local/support/sitemap.xml":
            return httpx.Response(200, text=sitemap_index)
        if str(request.url) == "https://mock.local/support/sub1.xml":
            return httpx.Response(200, text=sub1)
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        entries = await fetch_sitemap_entries(client, "https://mock.local/support/sitemap.xml")

    assert [e.url for e in entries] == ["https://mock.local/support/solutions/articles/1-alpha"]


def test_parse_article_html_extracts_sections_images_and_stable_hash() -> None:
    html_v1 = """<!doctype html>
    <html>
      <head><title>Profile Tabs : Brilliant Directories</title></head>
      <body>
        <nav class="breadcrumb">
          <a href="/support/home">Home</a>
          <a href="/support/solutions/folders/5">Member Management</a>
        </nav>
        <article>
          <h1 class="heading">How to Configure Profile Tabs</h1>
          <div class="article-body">
            <p>Overview paragraph explaining tabs.</p>
            <h2>Step 1: Open Design Settings</h2>
            <p>Navigate to Settings and click Design Settings.</p>
            <img src="/images/design-settings.png" alt="Design Settings menu" />
            <div class="article-votes">Was this helpful? Yes No</div>
            <script>console.log("noise v1");</script>
          </div>
        </article>
      </body>
    </html>"""

    # Same article content, different noise script/footer -> content_hash must match!
    html_v1_noise_changed = html_v1.replace("noise v1", "noise v999")

    url = "https://support.brilliantdirectories.com/support/solutions/articles/123-profile-tabs"
    parsed1 = parse_article_html(url, html_v1)
    parsed2 = parse_article_html(url, html_v1_noise_changed)

    assert parsed1.title == "How to Configure Profile Tabs"
    assert parsed1.category == "Member Management"
    assert len(parsed1.sections) == 2
    assert parsed1.sections[0].heading == "How to Configure Profile Tabs"
    assert "Overview paragraph" in parsed1.sections[0].text
    assert parsed1.sections[1].heading == "Step 1: Open Design Settings"
    assert "Was this helpful?" not in parsed1.raw_text
    assert "console.log" not in parsed1.raw_text

    assert len(parsed1.images) == 1
    img = parsed1.images[0]
    assert img.image_url == "https://support.brilliantdirectories.com/images/design-settings.png"
    assert img.alt_text == "Design Settings menu"
    assert "Step 1: Open Design Settings" in img.surrounding_text

    assert parsed1.content_hash == parsed2.content_hash
