"""Heading-aware chunking that binds article sections with nearby screenshot context."""

from __future__ import annotations

import re

from app.models import ArticleChunk, ArticleImage, ArticleSection


def _split_text_with_overlap(text: str, max_chars: int = 900, overlap_chars: int = 150) -> list[str]:
    """Split long section text cleanly near sentence/word boundaries."""
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not cleaned:
        return []
    if len(cleaned) <= max_chars:
        return [cleaned]

    chunks: list[str] = []
    start = 0
    while start < len(cleaned):
        end = min(len(cleaned), start + max_chars)
        if end < len(cleaned):
            # Prefer breaking at a sentence boundary or space instead of mid-word.
            sentence_break = cleaned.rfind(". ", start + max_chars // 2, end)
            if sentence_break != -1:
                end = sentence_break + 1
            else:
                space_break = cleaned.rfind(" ", start + max_chars // 2, end)
                if space_break != -1:
                    end = space_break
        piece = cleaned[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(cleaned):
            break
        start = max(start + 1, end - overlap_chars)
    return chunks


def _match_images_to_section(section: ArticleSection, images: list[ArticleImage]) -> list[ArticleImage]:
    """Match images whose surrounding context references this section heading."""
    heading_lower = section.heading.strip().lower()
    matched: list[ArticleImage] = []
    for img in images:
        ctx_lower = img.surrounding_text.lower()
        if heading_lower and heading_lower in ctx_lower:
            matched.append(img)
    return matched


def build_article_chunks(
    *,
    article_id: str,
    url: str,
    title: str,
    sections: list[ArticleSection],
    images: list[ArticleImage],
    max_chars: int = 900,
    overlap_chars: int = 150,
) -> list[ArticleChunk]:
    """Create heading-aware chunks combining clean article text and screenshot summaries."""
    chunks: list[ArticleChunk] = []
    matched_urls: set[str] = set()
    chunk_idx = 0

    for section in sections:
        sec_images = _match_images_to_section(section, images)
        for img in sec_images:
            matched_urls.add(img.image_url)

        image_notes: list[str] = []
        image_urls: list[str] = []
        for img in sec_images:
            image_urls.append(img.image_url)
            desc = img.vision_summary or img.alt_text
            if desc:
                image_notes.append(f"[Screenshot: {desc}]")

        text_pieces = _split_text_with_overlap(
            section.text, max_chars=max_chars, overlap_chars=overlap_chars
        )
        if not text_pieces and image_notes:
            text_pieces = [" ".join(image_notes)]
            image_notes = []

        for piece_pos, piece in enumerate(text_pieces):
            chunk_text = f"{title} — {section.heading}\n{piece}"
            # Attach section screenshot notes to the first chunk of that section.
            if piece_pos == 0 and image_notes:
                chunk_text = f"{chunk_text}\n" + "\n".join(image_notes)

            chunks.append(
                ArticleChunk(
                    chunk_id=f"{article_id}__chunk_{chunk_idx}",
                    article_id=article_id,
                    url=url,
                    title=title,
                    section_heading=section.heading,
                    text=chunk_text,
                    image_urls=image_urls,
                    source_type="article",
                )
            )
            chunk_idx += 1

    # Ensure unattached article screenshots with vision summaries are still searchable.
    unmatched = [
        img
        for img in images
        if img.image_url not in matched_urls and (img.vision_summary or img.alt_text)
    ]
    if unmatched:
        notes = "\n".join(
            f"[Screenshot ({img.alt_text or 'UI'}): {img.vision_summary or img.alt_text}]"
            for img in unmatched
        )
        chunks.append(
            ArticleChunk(
                chunk_id=f"{article_id}__chunk_{chunk_idx}",
                article_id=article_id,
                url=url,
                title=title,
                section_heading="Screenshots & Visual Walkthrough",
                text=f"{title} — Screenshots & Visual Walkthrough\n{notes}",
                image_urls=[img.image_url for img in unmatched],
                source_type="article",
            )
        )

    return chunks
