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
    ArticleChunk,
    ArticleDetailResponse,
    ArticleListResponse,
    CrawlStatusResponse,
    CrawlSyncRequest,
    CrawlSyncResponse,
    ErrorDetail,
    ErrorEnvelope,
    EscalationCreateRequest,
    EscalationCreateResponse,
    EscalationListResponse,
    EscalationResolveRequest,
    EscalationResolveResponse,
    HealthResponse,
    QueryRequest,
    QueryResponse,
)
from app.rag import RAGLLMBackend, RAGService
from app.retriever import HybridRetriever
from app.vision import ScreenshotAnalyzer, VisionBackend


def create_app(
    *,
    settings: Settings | None = None,
    client_factory=None,
    vision_backend: VisionBackend | None = None,
    rag_backend: RAGLLMBackend | None = None,
    embedding_function=None,
    base_backoff_seconds: float = 0.5,
) -> FastAPI:
    """Construct and configure the Task 1 FastAPI application."""
    cfg = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = KnowledgeDatabase(cfg.db_path)
        await db.initialize()
        retriever = HybridRetriever(
            db,
            cfg.resolved_chroma_dir,
            embedding_function=embedding_function,
        )
        await retriever.initialize()
        vision_analyzer = ScreenshotAnalyzer(db, cfg, backend=vision_backend)
        rag_service = RAGService(db, retriever, cfg, llm_backend=rag_backend)
        engine = CrawlerEngine(
            db,
            cfg,
            vision_analyzer=vision_analyzer,
            retriever=retriever,
            client_factory=client_factory,
            base_backoff_seconds=base_backoff_seconds,
        )
        app.state.settings = cfg
        app.state.db = db
        app.state.retriever = retriever
        app.state.rag = rag_service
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
            analyze_images=payload.analyze_images,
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

    @app.post("/query", response_model=QueryResponse, tags=["RAG"])
    async def query_knowledge_brain(
        payload: QueryRequest, request: Request
    ) -> QueryResponse:
        rag_service: RAGService = request.app.state.rag
        try:
            return await rag_service.answer_query(payload)
        except RuntimeError as exc:
            raise HTTPException(
                status_code=503,
                detail=ErrorEnvelope(
                    error=ErrorDetail(
                        code="LLM_NOT_CONFIGURED",
                        message=str(exc),
                        details={},
                    )
                ).model_dump(),
            ) from exc

    @app.post(
        "/escalations",
        response_model=EscalationCreateResponse,
        status_code=201,
        tags=["Escalations"],
    )
    async def create_escalation(
        payload: EscalationCreateRequest, request: Request
    ) -> EscalationCreateResponse:
        db: KnowledgeDatabase = request.app.state.db
        escalation_id, created_at = await db.create_escalation(
            question=payload.question,
            context=payload.context,
            source_service=payload.source_service,
            source_ref_id=payload.source_ref_id,
        )
        return EscalationCreateResponse(
            escalation_id=escalation_id,
            status="open",
            created_at=created_at,
        )

    @app.get("/escalations", response_model=EscalationListResponse, tags=["Escalations"])
    async def list_escalations(
        request: Request,
        status: Literal["open", "resolved", "all"] = Query(default="all"),
    ) -> EscalationListResponse:
        db: KnowledgeDatabase = request.app.state.db
        items = await db.list_escalations(status=status)
        return EscalationListResponse(total=len(items), items=items)

    @app.post(
        "/escalations/{escalation_id}/resolve",
        response_model=EscalationResolveResponse,
        tags=["Escalations"],
    )
    async def resolve_escalation(
        escalation_id: str,
        payload: EscalationResolveRequest,
        request: Request,
    ) -> EscalationResolveResponse:
        db: KnowledgeDatabase = request.app.state.db
        retriever: HybridRetriever = request.app.state.retriever
        resolved = await db.resolve_escalation(
            escalation_id,
            expert_name=payload.expert_name,
            answer=payload.answer,
            notes=payload.notes,
        )
        if resolved is None:
            raise HTTPException(
                status_code=404,
                detail=ErrorEnvelope(
                    error=ErrorDetail(
                        code="ESCALATION_NOT_FOUND",
                        message=f"Escalation '{escalation_id}' was not found.",
                        details={"escalation_id": escalation_id},
                    )
                ).model_dump(),
            )

        memory_text = (
            f"Question: {resolved.question}\n"
            f"Verified Expert Answer: {resolved.expert_answer}\n"
            + (f"Notes: {resolved.expert_notes}" if resolved.expert_notes else "")
        ).strip()
        chunk = ArticleChunk(
            chunk_id=f"{escalation_id}__mem_v{resolved.memory_version}",
            article_id=escalation_id,
            url=f"escalation://{escalation_id}",
            title=f"Verified Expert Answer: {resolved.question[:120]}",
            section_heading=f"Expert Resolution v{resolved.memory_version} ({resolved.expert_name})",
            text=memory_text,
            image_urls=[],
            source_type="escalation_memory",
        )
        await retriever.index_article_chunks(escalation_id, [chunk])

        assert resolved.resolved_at is not None
        return EscalationResolveResponse(
            escalation_id=resolved.escalation_id,
            status="resolved",
            memory_version=resolved.memory_version,
            resolved_at=resolved.resolved_at,
        )

    return app


app = create_app()
