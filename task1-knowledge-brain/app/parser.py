"""Clean HTML article parser, section hierarchy extractor, and image metadata linker."""

from __future__ import annotations

import hashlib
import json
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from app.models import ArticleImage, ArticleSection, ParsedArticle

NOISE_SELECTORS = (
    "script",
    "style",
    "noscript",
    "iframe",
    "nav",
    "header",
    "footer",
    "aside",
    ".breadcrumb",
    ".breadcrumbs",
    ".article-votes",
    ".article-feedback",
    ".cookie-banner",
    ".related-articles",
)

ARTICLE_CONTAINER_SELECTORS = (
    "article .article-body",
    ".article-body",
    "#article-body",
    "article",
    "main",
    ".content",
)

HEADING_TAGS = {"h1", "h2", "h3", "h4"}
IGNORED_IMAGE_PREFIXES = ("data:image/gif;base64,R0lGOD",)


def _normalize_whitespace(text: str) -> str:
    """Collapse excessive spaces/newlines cleanly while preserving readable spacing."""
    return re.sub(r"\s+", " ", text).strip()


def _sha256_prefixed(payload: str) -> str:
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _extract_title(soup: BeautifulSoup) -> str:
    """Prefer main article H1, falling back to HTML <title>."""
    for selector in ("h1.heading", "article h1", "main h1", "h1"):
        node = soup.select_one(selector)
        if node:
            text = _normalize_whitespace(node.get_text(" ", strip=True))
            if text:
                return text

    if soup.title and soup.title.string:
        raw_title = _normalize_whitespace(soup.title.string)
        # Strip common Freshdesk site suffix if present.
        return raw_title.split(" : ")[0].strip() or raw_title
    return "Untitled Support Article"


def _extract_category(soup: BeautifulSoup, title: str) -> str | None:
    """Extract breadcrumb folder/category before noise nodes are stripped."""
    crumbs = soup.select(".breadcrumb a, .breadcrumbs a, nav[aria-label='breadcrumb'] a")
    title_lower = title.strip().lower()
    ignored = {"home", "solutions", "solution home", "support"}
    labels: list[str] = []
    for crumb in crumbs:
        href = str(crumb.get("href") or "").lower()
        if "/articles/" in href:
            continue
        label = _normalize_whitespace(crumb.get_text(" ", strip=True))
        if not label or label.lower() in ignored or label.lower() == title_lower:
            continue
        labels.append(label)
    return labels[-1] if labels else None


def _select_article_body(soup: BeautifulSoup) -> Tag:
    """Locate the primary article body container or fall back to <body> / root."""
    for selector in ARTICLE_CONTAINER_SELECTORS:
        found = soup.select_one(selector)
        if found is not None:
            return found
    return soup.body if soup.body is not None else soup


def _extract_sections(body: Tag, fallback_title: str) -> list[ArticleSection]:
    """Walk headings and block elements to preserve section hierarchy."""
    sections: list[ArticleSection] = []
    current_heading = fallback_title
    current_parts: list[str] = []

    def _flush() -> None:
        combined = "\n".join(p for p in current_parts if p).strip()
        if combined:
            sections.append(ArticleSection(heading=current_heading, text=combined))
        current_parts.clear()

    block_tags = {"p", "li", "pre", "code", "blockquote", "td", "th"}
    for element in body.descendants:
        if not isinstance(element, Tag):
            continue
        tag_name = element.name.lower()
        if tag_name in HEADING_TAGS:
            heading_text = _normalize_whitespace(element.get_text(" ", strip=True))
            if heading_text:
                _flush()
                current_heading = heading_text
        elif tag_name in block_tags:
            # Skip nested blocks whose parent block already emits their text.
            if any(
                isinstance(parent, Tag) and parent.name.lower() in block_tags
                for parent in element.parents
                if parent is not body
            ):
                continue
            text = _normalize_whitespace(element.get_text(" ", strip=True))
            if text and text != current_heading:
                current_parts.append(text)

    _flush()

    if not sections:
        fallback_text = _normalize_whitespace(body.get_text(" ", strip=True))
        if fallback_text:
            sections.append(ArticleSection(heading=fallback_title, text=fallback_text))

    return sections


def _extract_surrounding_text(img: Tag) -> str:
    """Capture nearby heading or paragraph text to anchor an image to its context."""
    parts: list[str] = []
    parent_text = _normalize_whitespace(img.parent.get_text(" ", strip=True)) if img.parent else ""
    if parent_text:
        parts.append(parent_text[:240])

    prev_heading = img.find_previous(["h1", "h2", "h3", "h4"])
    if prev_heading:
        heading_txt = _normalize_whitespace(prev_heading.get_text(" ", strip=True))
        if heading_txt and heading_txt not in parts:
            parts.insert(0, f"Section: {heading_txt}")

    return " | ".join(parts)[:400]


def _extract_images(body: Tag, base_url: str) -> list[ArticleImage]:
    """Extract unique content images with resolved URLs and nearby text context."""
    images: list[ArticleImage] = []
    seen_urls: set[str] = set()

    for img in body.find_all("img"):
        raw_src = (img.get("src") or img.get("data-src") or "").strip()
        if not raw_src or raw_src.startswith(IGNORED_IMAGE_PREFIXES):
            continue

        resolved_url = urljoin(base_url, raw_src)
        if resolved_url in seen_urls:
            continue
        seen_urls.add(resolved_url)

        alt_text = _normalize_whitespace(str(img.get("alt") or ""))
        surrounding = _extract_surrounding_text(img)
        images.append(
            ArticleImage(
                image_url=resolved_url,
                image_hash=_sha256_prefixed(resolved_url),
                alt_text=alt_text,
                surrounding_text=surrounding,
                vision_summary=None,
            )
        )

    return images


def parse_article_html(url: str, html: str) -> ParsedArticle:
    """Parse raw article HTML into normalized sections, images, and deterministic hash."""
    soup = BeautifulSoup(html, "lxml")
    title = _extract_title(soup)
    category = _extract_category(soup, title)

    # Remove navigation, scripts, and feedback widgets before extracting body text/images.
    body = _select_article_body(soup)
    for selector in NOISE_SELECTORS:
        for noise in body.select(selector):
            noise.decompose()

    sections = _extract_sections(body, title)
    images = _extract_images(body, url)
    raw_text = "\n\n".join(f"## {s.heading}\n{s.text}" for s in sections)

    hash_payload = json.dumps(
        {
            "title": title,
            "category": category,
            "sections": [s.model_dump() for s in sections],
            "image_urls": [img.image_url for img in images],
        },
        sort_keys=True,
    )

    return ParsedArticle(
        url=url,
        title=title,
        category=category,
        sections=sections,
        images=images,
        raw_text=raw_text,
        content_hash=_sha256_prefixed(hash_payload),
    )
