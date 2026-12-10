"""FastAPI entrypoint for Task 1: Knowledge Brain."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import Settings, load_settings
from app.crawler import CrawlerEngine
from app.db import KnowledgeDatabase, utc_now_iso
from app.models import (
    ArticleDetailResponse,
    ArticleListResponse,
    CrawlStatusResponse,
    CrawlSyncRequest,
    CrawlSyncResponse,
    ErrorDetail,
    ErrorEnvelope,
    HealthResponse,
)


def create_app(
    *,
    settings: Settings | None = None,
    client_factory=None,
    base_backoff_seconds: float = 0.5,
) -> FastAPI:
    """Construct and configure the Task 1 FastAPI application."""
    cfg = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = KnowledgeDatabase(cfg.db_path)
        await db.initialize()
        engine = CrawlerEngine(
            db,
            cfg,
            client_factory=client_factory,
            base_backoff_seconds=base_backoff_seconds,
        )
        app.state.settings = cfg
        app.state.db = db
        app.state.crawler = engine
        app.state.active_crawl_task = None
        try:
            yield
        finally:
            task: asyncio.Task[None] | None = app.state.active_crawl_task
            if task is not None and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
            await db.close()

    app = FastAPI(
        title="AI Tech Consultant — Task 1: Knowledge Brain",
        version=cfg.version,
        description=(
            "Single source of truth for Brilliant Directories documentation: "
            "polite sitemap crawler, incremental sync, multimodal RAG, and escalations."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(_request: Request, exc: HTTPException) -> JSONResponse:
        if isinstance(exc.detail, dict) and "error" in exc.detail:
            return JSONResponse(status_code=exc.status_code, content=exc.detail)
        payload = ErrorEnvelope(
            error=ErrorDetail(
                code=f"HTTP_{exc.status_code}",
                message=str(exc.detail),
                details={},
            )
        )
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        payload = ErrorEnvelope(
            error=ErrorDetail(
                code="VALIDATION_ERROR",
                message="Request payload or query parameters failed validation.",
                details={"errors": exc.errors()},
            )
        )
        return JSONResponse(status_code=422, content=payload.model_dump())

    @app.get("/health", response_model=HealthResponse, tags=["System"])
    async def get_health(request: Request) -> HealthResponse:
        db: KnowledgeDatabase = request.app.state.db
        s: Settings = request.app.state.settings
        stats = await db.get_health_stats()
        return HealthResponse(
            status="ok",
            service=s.service_name,
            version=s.version,
            timestamp=utc_now_iso(),
            anthropic_configured=s.anthropic_configured,
            default_model=s.default_model,
            stats=stats,
        )

    @app.post(
        "/crawl/sync",
        response_model=CrawlSyncResponse,
        status_code=202,
        tags=["Crawler"],
    )
    async def start_crawl_sync(
        payload: CrawlSyncRequest,
        request: Request,
        wait: bool = Query(default=False, description="Block until sync completes (testing/CLI)."),
    ) -> CrawlSyncResponse:
        active_task: asyncio.Task[None] | None = request.app.state.active_crawl_task
        if active_task is not None and not active_task.done():
            raise HTTPException(
                status_code=409,
                detail=ErrorEnvelope(
                    error=ErrorDetail(
                        code="CRAWL_ALREADY_RUNNING",
                        message="A crawl/sync job is already in progress.",
                        details={},
                    )
                ).model_dump(),
            )

        engine: CrawlerEngine = request.app.state.crawler
        job_id = await engine.prepare_job(
            max_articles=payload.max_articles,
            force_reindex=payload.force_reindex,
            resume_job_id=payload.resume_job_id,
        )

        coro = engine.run_sync(
            job_id,
            max_articles=payload.max_articles,
            force_reindex=payload.force_reindex,
            resume_job_id=payload.resume_job_id,
        )

        if wait:
            await coro
            final_status = await request.app.state.db.get_crawl_status(job_id)
            return CrawlSyncResponse(
                job_id=job_id,
                status="failed" if final_status.status == "failed" else "completed",
                message="Incremental sync finished.",
            )

        request.app.state.active_crawl_task = asyncio.create_task(coro)
        return CrawlSyncResponse(
            job_id=job_id,
            status="running",
            message="Incremental sync started.",
        )

    @app.get("/crawl/status", response_model=CrawlStatusResponse, tags=["Crawler"])
    async def get_crawl_status(
        request: Request,
        job_id: str | None = Query(default=None),
    ) -> CrawlStatusResponse:
        db: KnowledgeDatabase = request.app.state.db
        return await db.get_crawl_status(job_id)

    @app.get("/articles", response_model=ArticleListResponse, tags=["Articles"])
    async def list_articles(
        request: Request,
        status: Literal["active", "deleted", "all"] = Query(default="active"),
        q: str | None = Query(default=None),
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> ArticleListResponse:
        db: KnowledgeDatabase = request.app.state.db
        total, items = await db.list_articles(status=status, query=q, limit=limit, offset=offset)
        return ArticleListResponse(total=total, items=items)

    @app.get(
        "/articles/{article_id}",
        response_model=ArticleDetailResponse,
        tags=["Articles"],
    )
    async def get_article_detail(article_id: str, request: Request) -> ArticleDetailResponse:
        db: KnowledgeDatabase = request.app.state.db
        detail = await db.get_article_detail(article_id)
        if detail is None:
            raise HTTPException(
                status_code=404,
                detail=ErrorEnvelope(
                    error=ErrorDetail(
                        code="ARTICLE_NOT_FOUND",
                        message=f"Article '{article_id}' was not found.",
                        details={"article_id": article_id},
                    )
                ).model_dump(),
            )
        return detail

    return app


app = create_app()
