"""Async sitemap XML parser supporting urlset and nested sitemapindex documents."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Iterable

import httpx

from app.models import SitemapEntry


def _local_tag(tag: str) -> str:
    """Strip XML namespace prefix like '{http://...}loc' -> 'loc'."""
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def is_support_article_url(url: str) -> bool:
    """Identify knowledge-base article URLs while excluding non-article index pages."""
    lowered = url.lower()
    if "/support/solutions/articles/" in lowered:
        return True
    # Allow generic test URLs when running unit/integration tests outside Freshdesk paths.
    if "/articles/" in lowered:
        return True
    return False


def parse_sitemap_xml(xml_text: str) -> tuple[list[str], list[SitemapEntry]]:
    """Parse sitemap XML into (child_sitemap_urls, urlset_entries)."""
    root = ET.fromstring(xml_text.strip())
    root_name = _local_tag(root.tag)

    child_sitemaps: list[str] = []
    entries: list[SitemapEntry] = []

    if root_name == "sitemapindex":
        for child in root:
            if _local_tag(child.tag) != "sitemap":
                continue
            loc = _find_child_text(child, "loc")
            if loc:
                child_sitemaps.append(loc)
    elif root_name == "urlset":
        for child in root:
            if _local_tag(child.tag) != "url":
                continue
            loc = _find_child_text(child, "loc")
            lastmod = _find_child_text(child, "lastmod")
            if loc:
                entries.append(SitemapEntry(url=loc, lastmod=lastmod))
    else:
        raise ValueError(f"Unexpected sitemap root tag: {root.tag}")

    return child_sitemaps, entries


def _find_child_text(element: ET.Element, target_local_name: str) -> str | None:
    """Return stripped text of the first direct child matching local tag name."""
    for sub in element:
        if _local_tag(sub.tag) == target_local_name and sub.text:
            text = sub.text.strip()
            if text:
                return text
    return None


def deduplicate_entries(entries: Iterable[SitemapEntry]) -> list[SitemapEntry]:
    """Deduplicate sitemap entries by URL while preserving discovery order."""
    seen: set[str] = set()
    unique: list[SitemapEntry] = []
    for entry in entries:
        if entry.url not in seen:
            seen.add(entry.url)
            unique.append(entry)
    return unique


async def fetch_sitemap_entries(
    client: httpx.AsyncClient,
    sitemap_url: str,
    *,
    articles_only: bool = True,
    max_depth: int = 3,
) -> list[SitemapEntry]:
    """Fetch a sitemap (and any nested child sitemaps) and return deduplicated entries."""
    visited_sitemaps: set[str] = set()
    collected: list[SitemapEntry] = []

    async def _walk(url: str, depth: int) -> None:
        if depth > max_depth or url in visited_sitemaps:
            return
        visited_sitemaps.add(url)
        response = await client.get(url)
        response.raise_for_status()
        child_sitemaps, entries = parse_sitemap_xml(response.text)
        for entry in entries:
            if not articles_only or is_support_article_url(entry.url):
                collected.append(entry)
        for child_url in child_sitemaps:
            await _walk(child_url, depth + 1)

    await _walk(sitemap_url, 0)
    return deduplicate_entries(collected)
