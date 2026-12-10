"""Async SQLite state manifest for crawl checkpoints, articles, and sync history."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

import aiosqlite

from app.models import (
    ArticleChunk,
    ArticleDetailResponse,
    ArticleImage,
    ArticleSection,
    ArticleSummary,
    CrawlCounts,
    CrawlStatusResponse,
    EscalationItem,
    HealthStats,
    ParsedArticle,
)


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp with Z suffix."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def make_article_id(url: str) -> str:
    """Generate a stable deterministic article_id from its canonical URL."""
    digest = hashlib.sha256(url.strip().encode("utf-8")).hexdigest()[:12]
    return f"art_{digest}"


SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS articles (
    article_id TEXT PRIMARY KEY,
    url TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    category TEXT,
    status TEXT NOT NULL CHECK (status IN ('active', 'deleted')),
    content_hash TEXT NOT NULL,
    etag TEXT,
    last_modified TEXT,
    sitemap_lastmod TEXT,
    sections_json TEXT NOT NULL,
    images_json TEXT NOT NULL,
    raw_text TEXT NOT NULL,
    image_count INTEGER NOT NULL DEFAULT 0,
    last_crawled_at TEXT NOT NULL,
    deleted_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_articles_status ON articles(status);

CREATE TABLE IF NOT EXISTS crawl_jobs (
    job_id TEXT PRIMARY KEY,
    status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed')),
    max_articles INTEGER,
    force_reindex INTEGER NOT NULL DEFAULT 0,
    discovered_urls INTEGER NOT NULL DEFAULT 0,
    processed_urls INTEGER NOT NULL DEFAULT 0,
    new_articles INTEGER NOT NULL DEFAULT 0,
    modified_articles INTEGER NOT NULL DEFAULT 0,
    unchanged_articles INTEGER NOT NULL DEFAULT 0,
    soft_deleted_articles INTEGER NOT NULL DEFAULT 0,
    failed_urls INTEGER NOT NULL DEFAULT 0,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    last_error TEXT
);

CREATE TABLE IF NOT EXISTS crawl_checkpoints (
    job_id TEXT NOT NULL,
    url TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('new', 'modified', 'unchanged', 'failed')),
    error_message TEXT,
    processed_at TEXT NOT NULL,
    PRIMARY KEY (job_id, url),
    FOREIGN KEY (job_id) REFERENCES crawl_jobs(job_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS image_cache (
    image_hash TEXT PRIMARY KEY,
    image_url TEXT NOT NULL,
    vision_summary TEXT NOT NULL,
    model_used TEXT NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id TEXT PRIMARY KEY,
    article_id TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    section_heading TEXT NOT NULL,
    text TEXT NOT NULL,
    image_urls_json TEXT NOT NULL DEFAULT '[]',
    source_type TEXT NOT NULL CHECK (source_type IN ('article', 'escalation_memory')),
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chunks_article_id ON chunks(article_id);

CREATE TABLE IF NOT EXISTS escalations (
    escalation_id TEXT PRIMARY KEY,
    question TEXT NOT NULL,
    context TEXT,
    source_service TEXT NOT NULL,
    source_ref_id TEXT,
    status TEXT NOT NULL CHECK (status IN ('open', 'resolved')),
    expert_name TEXT,
    expert_answer TEXT,
    expert_notes TEXT,
    memory_version INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS query_logs (
    query_id TEXT PRIMARY KEY,
    caller_service TEXT NOT NULL,
    question TEXT NOT NULL,
    model_used TEXT NOT NULL,
    abstained INTEGER NOT NULL,
    confidence TEXT NOT NULL,
    latency_ms INTEGER NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
    created_at TEXT NOT NULL
);
"""


class KnowledgeDatabase:
    """Async SQLite repository encapsulating all Task 1 manifest state."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._conn: aiosqlite.Connection | None = None

    async def initialize(self) -> None:
        """Open SQLite connection and ensure schema exists."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.db_path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.executescript(SCHEMA_SQL)
        await self._conn.commit()

    async def close(self) -> None:
        """Close the SQLite connection cleanly."""
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("KnowledgeDatabase has not been initialized.")
        return self._conn

    async def get_health_stats(self) -> HealthStats:
        """Compute live corpus metrics for GET /health."""
        cursor = await self.conn.execute(
            """
            SELECT
                SUM(CASE WHEN status = 'active' THEN 1 ELSE 0 END) AS active_count,
                SUM(CASE WHEN status = 'deleted' THEN 1 ELSE 0 END) AS deleted_count
            FROM articles
            """
        )
        row = await cursor.fetchone()
        active_count = int(row["active_count"] or 0) if row else 0
        deleted_count = int(row["deleted_count"] or 0) if row else 0

        chunk_row = await (await self.conn.execute("SELECT COUNT(*) AS cnt FROM chunks")).fetchone()
        img_row = await (await self.conn.execute("SELECT COUNT(*) AS cnt FROM image_cache")).fetchone()
        esc_row = await (
            await self.conn.execute("SELECT COUNT(*) AS cnt FROM escalations WHERE status = 'open'")
        ).fetchone()

        return HealthStats(
            active_articles=active_count,
            deleted_articles=deleted_count,
            total_chunks=int(chunk_row["cnt"]) if chunk_row else 0,
            analyzed_images=int(img_row["cnt"]) if img_row else 0,
            open_escalations=int(esc_row["cnt"]) if esc_row else 0,
        )

    async def get_article_manifest_by_url(self, url: str) -> dict[str, str | None] | None:
        """Return lightweight sync state (hash, conditional headers, status) for a URL."""
        cursor = await self.conn.execute(
            """
            SELECT article_id, url, status, content_hash, etag, last_modified, sitemap_lastmod
            FROM articles
            WHERE url = ?
            """,
            (url,),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        return dict(row)

    async def upsert_article(
        self,
        article: ParsedArticle,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
        sitemap_lastmod: str | None = None,
        force_reindex: bool = False,
    ) -> Literal["new", "modified", "unchanged"]:
        """Insert or update an article and classify whether content changed."""
        now = utc_now_iso()
        existing = await self.get_article_manifest_by_url(article.url)

        if existing is None:
            article_id = make_article_id(article.url)
            await self.conn.execute(
                """
                INSERT INTO articles (
                    article_id, url, title, category, status, content_hash,
                    etag, last_modified, sitemap_lastmod,
                    sections_json, images_json, raw_text, image_count,
                    last_crawled_at, deleted_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
                """,
                (
                    article_id,
                    article.url,
                    article.title,
                    article.category,
                    article.content_hash,
                    etag,
                    last_modified,
                    sitemap_lastmod,
                    json.dumps([s.model_dump() for s in article.sections]),
                    json.dumps([img.model_dump() for img in article.images]),
                    article.raw_text,
                    len(article.images),
                    now,
                    now,
                    now,
                ),
            )
            await self.conn.commit()
            return "new"

        is_same_hash = existing["content_hash"] == article.content_hash
        was_deleted = existing["status"] == "deleted"
        if is_same_hash and not was_deleted and not force_reindex:
            await self.conn.execute(
                """
                UPDATE articles
                SET etag = COALESCE(?, etag),
                    last_modified = COALESCE(?, last_modified),
                    sitemap_lastmod = COALESCE(?, sitemap_lastmod),
                    last_crawled_at = ?
                WHERE url = ?
                """,
                (etag, last_modified, sitemap_lastmod, now, article.url),
            )
            await self.conn.commit()
            return "unchanged"

        await self.conn.execute(
            """
            UPDATE articles
            SET title = ?,
                category = ?,
                status = 'active',
                content_hash = ?,
                etag = ?,
                last_modified = ?,
                sitemap_lastmod = ?,
                sections_json = ?,
                images_json = ?,
                raw_text = ?,
                image_count = ?,
                last_crawled_at = ?,
                deleted_at = NULL,
                updated_at = ?
            WHERE url = ?
            """,
            (
                article.title,
                article.category,
                article.content_hash,
                etag,
                last_modified,
                sitemap_lastmod,
                json.dumps([s.model_dump() for s in article.sections]),
                json.dumps([img.model_dump() for img in article.images]),
                article.raw_text,
                len(article.images),
                now,
                now,
                article.url,
            ),
        )
        await self.conn.commit()
        return "modified"

    async def touch_unchanged_article(
        self,
        url: str,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
        sitemap_lastmod: str | None = None,
    ) -> None:
        """Update crawl timestamp/headers after a 304 Not Modified response."""
        now = utc_now_iso()
        await self.conn.execute(
            """
            UPDATE articles
            SET etag = COALESCE(?, etag),
                last_modified = COALESCE(?, last_modified),
                sitemap_lastmod = COALESCE(?, sitemap_lastmod),
                last_crawled_at = ?
            WHERE url = ?
            """,
            (etag, last_modified, sitemap_lastmod, now, url),
        )
        await self.conn.commit()

    async def soft_delete_missing_article_ids(self, active_sitemap_urls: set[str]) -> list[str]:
        """Soft-delete active articles missing from a full sitemap and return their IDs."""
        cursor = await self.conn.execute(
            "SELECT article_id, url FROM articles WHERE status = 'active'"
        )
        rows = await cursor.fetchall()
        missing_ids = [row["article_id"] for row in rows if row["url"] not in active_sitemap_urls]
        if not missing_ids:
            return []

        now = utc_now_iso()
        placeholders = ",".join("?" for _ in missing_ids)
        await self.conn.execute(
            f"""
            UPDATE articles
            SET status = 'deleted', deleted_at = ?, updated_at = ?
            WHERE article_id IN ({placeholders})
            """,
            [now, now, *missing_ids],
        )
        await self.conn.commit()
        return missing_ids

    async def soft_delete_missing_articles(self, active_sitemap_urls: set[str]) -> int:
        """Soft-delete active articles whose URLs disappeared from a full sitemap."""
        return len(await self.soft_delete_missing_article_ids(active_sitemap_urls))

    async def list_articles(
        self,
        *,
        status: Literal["active", "deleted", "all"] = "active",
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[int, list[ArticleSummary]]:
        """List articles with status filtering, substring search, and pagination."""
        clauses: list[str] = []
        params: list[object] = []

        if status != "all":
            clauses.append("status = ?")
            params.append(status)

        if query:
            clauses.append("(LOWER(title) LIKE ? OR LOWER(url) LIKE ?)")
            pattern = f"%{query.strip().lower()}%"
            params.extend([pattern, pattern])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        count_cursor = await self.conn.execute(
            f"SELECT COUNT(*) AS cnt FROM articles {where_sql}",
            params,
        )
        count_row = await count_cursor.fetchone()
        total = int(count_row["cnt"]) if count_row else 0

        rows_cursor = await self.conn.execute(
            f"""
            SELECT article_id, url, title, category, status, content_hash, image_count, last_crawled_at
            FROM articles
            {where_sql}
            ORDER BY last_crawled_at DESC, article_id ASC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        )
        rows = await rows_cursor.fetchall()
        items = [ArticleSummary(**dict(r)) for r in rows]
        return total, items

    async def get_article_detail(self, article_id: str) -> ArticleDetailResponse | None:
        """Return full article structure including sections and image metadata."""
        cursor = await self.conn.execute(
            "SELECT * FROM articles WHERE article_id = ?",
            (article_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return None

        sections = [ArticleSection(**s) for s in json.loads(row["sections_json"])]
        images = [ArticleImage(**img) for img in json.loads(row["images_json"])]
        return ArticleDetailResponse(
            article_id=row["article_id"],
            url=row["url"],
            title=row["title"],
            category=row["category"],
            status=row["status"],
            content_hash=row["content_hash"],
            sections=sections,
            images=images,
            raw_text=row["raw_text"],
            last_crawled_at=row["last_crawled_at"],
            deleted_at=row["deleted_at"],
        )

    async def create_crawl_job(
        self,
        job_id: str,
        *,
        max_articles: int | None,
        force_reindex: bool,
        discovered_urls: int = 0,
    ) -> None:
        """Create a new crawl_jobs row in running state."""
        await self.conn.execute(
            """
            INSERT INTO crawl_jobs (
                job_id, status, max_articles, force_reindex,
                discovered_urls, started_at
            ) VALUES (?, 'running', ?, ?, ?, ?)
            """,
            (job_id, max_articles, 1 if force_reindex else 0, discovered_urls, utc_now_iso()),
        )
        await self.conn.commit()

    async def set_job_discovered_urls(self, job_id: str, discovered_urls: int) -> None:
        """Record the discovered URL count for a running job."""
        await self.conn.execute(
            "UPDATE crawl_jobs SET discovered_urls = ?, status = 'running', finished_at = NULL WHERE job_id = ?",
            (discovered_urls, job_id),
        )
        await self.conn.commit()

    async def get_checkpointed_urls(self, job_id: str) -> set[str]:
        """Return URLs already processed for a job so interrupted runs resume cleanly."""
        cursor = await self.conn.execute(
            "SELECT url FROM crawl_checkpoints WHERE job_id = ? AND outcome != 'failed'",
            (job_id,),
        )
        rows = await cursor.fetchall()
        return {row["url"] for row in rows}

    async def record_checkpoint(
        self,
        job_id: str,
        url: str,
        outcome: Literal["new", "modified", "unchanged", "failed"],
        error_message: str | None = None,
    ) -> None:
        """Persist a single URL outcome and recompute job progress counters atomically."""
        now = utc_now_iso()
        await self.conn.execute(
            """
            INSERT INTO crawl_checkpoints (job_id, url, outcome, error_message, processed_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(job_id, url) DO UPDATE SET
                outcome = excluded.outcome,
                error_message = excluded.error_message,
                processed_at = excluded.processed_at
            """,
            (job_id, url, outcome, error_message, now),
        )
        # Recompute counters from checkpoints so resume never double-counts.
        await self.conn.execute(
            """
            UPDATE crawl_jobs
            SET processed_urls = (SELECT COUNT(*) FROM crawl_checkpoints WHERE job_id = ?),
                new_articles = (SELECT COUNT(*) FROM crawl_checkpoints WHERE job_id = ? AND outcome = 'new'),
                modified_articles = (SELECT COUNT(*) FROM crawl_checkpoints WHERE job_id = ? AND outcome = 'modified'),
                unchanged_articles = (SELECT COUNT(*) FROM crawl_checkpoints WHERE job_id = ? AND outcome = 'unchanged'),
                failed_urls = (SELECT COUNT(*) FROM crawl_checkpoints WHERE job_id = ? AND outcome = 'failed'),
                last_error = COALESCE(?, last_error)
            WHERE job_id = ?
            """,
            (job_id, job_id, job_id, job_id, job_id, error_message, job_id),
        )
        await self.conn.commit()

    async def finish_crawl_job(
        self,
        job_id: str,
        *,
        status: Literal["completed", "failed"],
        soft_deleted_articles: int = 0,
        last_error: str | None = None,
    ) -> None:
        """Finalize a crawl job with completion status and soft-delete count."""
        await self.conn.execute(
            """
            UPDATE crawl_jobs
            SET status = ?,
                soft_deleted_articles = ?,
                finished_at = ?,
                last_error = COALESCE(?, last_error)
            WHERE job_id = ?
            """,
            (status, soft_deleted_articles, utc_now_iso(), last_error, job_id),
        )
        await self.conn.commit()

    async def get_crawl_status(self, job_id: str | None = None) -> CrawlStatusResponse:
        """Fetch status for a specific job_id or the most recent crawl job."""
        if job_id:
            cursor = await self.conn.execute(
                "SELECT * FROM crawl_jobs WHERE job_id = ?",
                (job_id,),
            )
        else:
            cursor = await self.conn.execute(
                "SELECT * FROM crawl_jobs ORDER BY started_at DESC, rowid DESC LIMIT 1"
            )
        row = await cursor.fetchone()
        if row is None:
            return CrawlStatusResponse(status="idle")

        return CrawlStatusResponse(
            job_id=row["job_id"],
            status=row["status"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            counts=CrawlCounts(
                discovered_urls=row["discovered_urls"],
                processed_urls=row["processed_urls"],
                new_articles=row["new_articles"],
                modified_articles=row["modified_articles"],
                unchanged_articles=row["unchanged_articles"],
                soft_deleted_articles=row["soft_deleted_articles"],
                failed_urls=row["failed_urls"],
            ),
            last_error=row["last_error"],
        )

    # ------------------------------------------------------------------
    # Phase 2: Image Vision Cache, Chunks, Escalations, and Query Logs
    # ------------------------------------------------------------------

    async def get_cached_image_summary(self, image_hash: str) -> str | None:
        """Return cached Claude Vision description for an image_hash if present."""
        cursor = await self.conn.execute(
            "SELECT vision_summary FROM image_cache WHERE image_hash = ?",
            (image_hash,),
        )
        row = await cursor.fetchone()
        return str(row["vision_summary"]) if row else None

    async def save_cached_image_summary(
        self,
        *,
        image_hash: str,
        image_url: str,
        vision_summary: str,
        model_used: str,
        input_tokens: int = 0,
        output_tokens: int = 0,
    ) -> None:
        """Persist a screenshot vision summary keyed by image_hash."""
        await self.conn.execute(
            """
            INSERT INTO image_cache (
                image_hash, image_url, vision_summary, model_used,
                input_tokens, output_tokens, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(image_hash) DO UPDATE SET
                vision_summary = excluded.vision_summary,
                model_used = excluded.model_used
            """,
            (
                image_hash,
                image_url,
                vision_summary,
                model_used,
                input_tokens,
                output_tokens,
                utc_now_iso(),
            ),
        )
        await self.conn.commit()

    async def replace_article_chunks(self, article_id: str, chunks: list[ArticleChunk]) -> None:
        """Atomically replace all indexed chunks for an article or escalation memory."""
        now = utc_now_iso()
        await self.conn.execute("DELETE FROM chunks WHERE article_id = ?", (article_id,))
        for chunk in chunks:
            await self.conn.execute(
                """
                INSERT INTO chunks (
                    chunk_id, article_id, url, title, section_heading,
                    text, image_urls_json, source_type, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    chunk.chunk_id,
                    chunk.article_id,
                    chunk.url,
                    chunk.title,
                    chunk.section_heading,
                    chunk.text,
                    json.dumps(chunk.image_urls),
                    chunk.source_type,
                    now,
                ),
            )
        await self.conn.commit()

    async def delete_chunks_for_articles(self, article_ids: list[str]) -> None:
        """Delete indexed chunks for soft-deleted articles."""
        if not article_ids:
            return
        placeholders = ",".join("?" for _ in article_ids)
        await self.conn.execute(
            f"DELETE FROM chunks WHERE article_id IN ({placeholders})",
            article_ids,
        )
        await self.conn.commit()

    async def list_active_chunks(self) -> list[ArticleChunk]:
        """Load all chunks belonging to active articles or resolved escalation memories."""
        cursor = await self.conn.execute(
            """
            SELECT c.chunk_id, c.article_id, c.url, c.title, c.section_heading,
                   c.text, c.image_urls_json, c.source_type
            FROM chunks c
            LEFT JOIN articles a ON c.article_id = a.article_id
            WHERE c.source_type = 'escalation_memory'
               OR (c.source_type = 'article' AND a.status = 'active')
            ORDER BY c.chunk_id ASC
            """
        )
        rows = await cursor.fetchall()
        return [
            ArticleChunk(
                chunk_id=r["chunk_id"],
                article_id=r["article_id"],
                url=r["url"],
                title=r["title"],
                section_heading=r["section_heading"],
                text=r["text"],
                image_urls=json.loads(r["image_urls_json"]),
                source_type=r["source_type"],
            )
            for r in rows
        ]

    async def get_images_for_article_ids(self, article_ids: list[str]) -> dict[str, dict[str, object]]:
        """Look up active article images (with vision summaries) by article_id."""
        if not article_ids:
            return {}
        placeholders = ",".join("?" for _ in article_ids)
        cursor = await self.conn.execute(
            f"""
            SELECT article_id, url, title, images_json
            FROM articles
            WHERE status = 'active' AND article_id IN ({placeholders})
            """,
            article_ids,
        )
        rows = await cursor.fetchall()
        result: dict[str, dict[str, object]] = {}
        for row in rows:
            result[row["article_id"]] = {
                "article_url": row["url"],
                "article_title": row["title"],
                "images": [ArticleImage(**img) for img in json.loads(row["images_json"])],
            }
        return result

    async def create_escalation(
        self,
        *,
        question: str,
        context: str | None,
        source_service: str,
        source_ref_id: str | None,
    ) -> tuple[str, str]:
        """Create a new open Human Escalation task and return (escalation_id, created_at)."""
        escalation_id = f"esc_{uuid.uuid4().hex[:12]}"
        created_at = utc_now_iso()
        await self.conn.execute(
            """
            INSERT INTO escalations (
                escalation_id, question, context, source_service, source_ref_id,
                status, memory_version, created_at
            ) VALUES (?, ?, ?, ?, ?, 'open', 0, ?)
            """,
            (escalation_id, question, context, source_service, source_ref_id, created_at),
        )
        await self.conn.commit()
        return escalation_id, created_at

    async def get_escalation(self, escalation_id: str) -> EscalationItem | None:
        """Fetch a single escalation record by ID."""
        cursor = await self.conn.execute(
            "SELECT * FROM escalations WHERE escalation_id = ?",
            (escalation_id,),
        )
        row = await cursor.fetchone()
        return EscalationItem(**dict(row)) if row else None

    async def list_escalations(
        self, status: Literal["open", "resolved", "all"] = "all"
    ) -> list[EscalationItem]:
        """List human escalation tasks filtered by status."""
        if status == "all":
            cursor = await self.conn.execute(
                "SELECT * FROM escalations ORDER BY created_at DESC, rowid DESC"
            )
        else:
            cursor = await self.conn.execute(
                "SELECT * FROM escalations WHERE status = ? ORDER BY created_at DESC, rowid DESC",
                (status,),
            )
        rows = await cursor.fetchall()
        return [EscalationItem(**dict(r)) for r in rows]

    async def resolve_escalation(
        self,
        escalation_id: str,
        *,
        expert_name: str,
        answer: str,
        notes: str | None,
    ) -> EscalationItem | None:
        """Resolve an escalation and increment its memory_version."""
        existing = await self.get_escalation(escalation_id)
        if existing is None:
            return None

        resolved_at = utc_now_iso()
        next_version = existing.memory_version + 1
        await self.conn.execute(
            """
            UPDATE escalations
            SET status = 'resolved',
                expert_name = ?,
                expert_answer = ?,
                expert_notes = ?,
                memory_version = ?,
                resolved_at = ?
            WHERE escalation_id = ?
            """,
            (expert_name, answer, notes, next_version, resolved_at, escalation_id),
        )
        await self.conn.commit()
        return await self.get_escalation(escalation_id)

    async def log_query(
        self,
        *,
        caller_service: str,
        question: str,
        model_used: str,
        abstained: bool,
        confidence: str,
        latency_ms: int,
        input_tokens: int,
        output_tokens: int,
        estimated_cost_usd: float,
    ) -> None:
        """Record an audit log row for every POST /query request."""
        await self.conn.execute(
            """
            INSERT INTO query_logs (
                query_id, caller_service, question, model_used, abstained,
                confidence, latency_ms, input_tokens, output_tokens,
                estimated_cost_usd, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"qry_{uuid.uuid4().hex[:12]}",
                caller_service,
                question,
                model_used,
                1 if abstained else 0,
                confidence,
                latency_ms,
                input_tokens,
                output_tokens,
                estimated_cost_usd,
                utc_now_iso(),
            ),
        )
        await self.conn.commit()
