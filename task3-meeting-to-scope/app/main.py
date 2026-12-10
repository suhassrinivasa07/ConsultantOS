"""FastAPI entrypoint for Task 3: Meeting to Scope."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agents import MeetingToScopePipeline, ScopeLLMBackend, chunk_transcript
from app.config import Settings, load_settings
from app.db import ScopeDatabase, utc_now_iso
from app.models import (
    ApproveSOWRequest,
    CreateProjectRequest,
    ErrorDetail,
    ErrorEnvelope,
    HealthResponse,
    MarkSentRequest,
    MeetingType,
    ProcessPipelineResponse,
    ProcessTranscriptRequest,
    ProjectDetailResponse,
    ProjectListResponse,
    ProjectSummary,
    SOWVersionRecord,
    TranscriptRecord,
    UploadTranscriptRequest,
)
from app.task1_client import (
    HttpTask1Client,
    ITask1Client,
    Task1ContractError,
    Task1UnavailableError,
)

SAMPLE_PROJECTS: tuple[dict[str, object], ...] = (
    {
        "name": "VetCare Regional Directory",
        "client_name": "VetCare Northwest",
        "description": "Regional veterinary clinic directory with discovery (1A) and scope-change follow-up (1B).",
        "transcripts": [
            {
                "filename": "01a_vetcare_discovery.txt",
                "title": "Meeting 1A — VetCare Discovery Call",
                "meeting_type": "discovery",
            },
            {
                "filename": "01b_vetcare_followup.txt",
                "title": "Meeting 1B — VetCare Follow-Up & Scope Change",
                "meeting_type": "followup",
            },
        ],
    },
    {
        "name": "Metro Chamber of Commerce",
        "client_name": "Metro Chamber",
        "description": "600-member spreadsheet migration, Stripe tiers, newsletter limits, and WordPress SSO.",
        "transcripts": [
            {
                "filename": "02_localchamber_discovery.txt",
                "title": "Discovery Call — Metro Chamber Migration",
                "meeting_type": "discovery",
            },
        ],
    },
    {
        "name": "LegalLink Referral Network",
        "client_name": "LegalLink EU",
        "description": "Claimable EU law firm directory with video embeds, Google Maps, and GDPR controls.",
        "transcripts": [
            {
                "filename": "03_legallink_discovery.txt",
                "title": "Discovery Call — LegalLink EU",
                "meeting_type": "discovery",
            },
        ],
    },
)


def create_app(
    *,
    settings: Settings | None = None,
    task1_client: ITask1Client | None = None,
    llm_backend: ScopeLLMBackend | None = None,
) -> FastAPI:
    """Construct and configure the Task 3 FastAPI application."""
    cfg = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = ScopeDatabase(cfg.db_path)
        await db.initialize()
        t1_client: ITask1Client = task1_client or HttpTask1Client(
            cfg.task1_api_url, cfg.task1_timeout_seconds
        )
        pipeline = MeetingToScopePipeline(t1_client, cfg, llm_backend=llm_backend)

        app.state.settings = cfg
        app.state.db = db
        app.state.task1_client = t1_client
        app.state.pipeline = pipeline
        try:
            yield
        finally:
            await db.close()

    app = FastAPI(
        title="AI Tech Consultant — Task 3: Meeting to Scope",
        version=cfg.version,
        description=(
            "Multi-agent meeting-to-SOW pipeline querying Task 1 exclusively via HTTP, "
            "with human baseline approval gating and follow-up scope diffing."
        ),
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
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
                message="Request payload failed validation.",
                details={"errors": exc.errors()},
            )
        )
        return JSONResponse(status_code=422, content=payload.model_dump())

    @app.get("/health", response_model=HealthResponse, tags=["System"])
    async def get_health(request: Request) -> HealthResponse:
        db: ScopeDatabase = request.app.state.db
        s: Settings = request.app.state.settings
        t1: ITask1Client = request.app.state.task1_client

        reachable = False
        t1_err: str | None = None
        try:
            await t1.check_health()
            reachable = True
        except Exception as exc:  # noqa: BLE001
            t1_err = str(exc)

        stats = await db.get_health_stats()
        return HealthResponse(
            status="ok",
            service=s.service_name,
            version=s.version,
            timestamp=utc_now_iso(),
            anthropic_configured=s.anthropic_configured,
            default_model=s.default_model,
            task1_api_url=s.task1_api_url,
            task1_reachable=reachable,
            task1_error=t1_err,
            stats=stats,
        )

    @app.post("/transcripts/seed-samples", status_code=201, tags=["Projects"])
    async def seed_sample_transcripts(request: Request) -> dict[str, object]:
        db: ScopeDatabase = request.app.state.db
        s: Settings = request.app.state.settings
        created_projects = 0
        created_transcripts = 0

        for proj_spec in SAMPLE_PROJECTS:
            proj, p_new = await db.create_project(
                name=str(proj_spec["name"]),
                client_name=str(proj_spec["client_name"]),
                description=str(proj_spec["description"]),
            )
            if p_new:
                created_projects += 1

            transcripts_list = proj_spec["transcripts"]
            assert isinstance(transcripts_list, list)
            for t_spec in transcripts_list:
                file_path: Path = s.transcripts_dir / str(t_spec["filename"])
                if not file_path.exists():
                    continue
                raw_text = file_path.read_text(encoding="utf-8")
                chunks = chunk_transcript(raw_text)
                m_type: MeetingType = (
                    "followup" if t_spec["meeting_type"] == "followup" else "discovery"
                )
                _, t_new = await db.add_transcript(
                    project_id=proj.project_id,
                    title=str(t_spec["title"]),
                    meeting_type=m_type,
                    raw_text=raw_text,
                    chunks=chunks,
                )
                if t_new:
                    created_transcripts += 1

        return {
            "created_projects": created_projects,
            "created_transcripts": created_transcripts,
        }

    @app.get("/projects", response_model=ProjectListResponse, tags=["Projects"])
    async def list_projects(request: Request) -> ProjectListResponse:
        db: ScopeDatabase = request.app.state.db
        items = await db.list_projects()
        return ProjectListResponse(total=len(items), items=items)

    @app.post("/projects", response_model=ProjectSummary, status_code=201, tags=["Projects"])
    async def create_project(
        payload: CreateProjectRequest, request: Request
    ) -> ProjectSummary:
        db: ScopeDatabase = request.app.state.db
        summary, _ = await db.create_project(
            name=payload.name,
            client_name=payload.client_name,
            description=payload.description,
        )
        return summary

    @app.get("/projects/{project_id}", response_model=ProjectDetailResponse, tags=["Projects"])
    async def get_project_detail(project_id: str, request: Request) -> ProjectDetailResponse:
        db: ScopeDatabase = request.app.state.db
        detail = await db.get_project_detail(project_id)
        if detail is None:
            raise HTTPException(
                status_code=404,
                detail=ErrorEnvelope(
                    error=ErrorDetail(
                        code="PROJECT_NOT_FOUND",
                        message=f"Project '{project_id}' was not found.",
                        details={"project_id": project_id},
                    )
                ).model_dump(),
            )
        return detail

    @app.post(
        "/projects/{project_id}/transcripts",
        response_model=TranscriptRecord,
        status_code=201,
        tags=["Transcripts"],
    )
    async def upload_transcript(
        project_id: str, payload: UploadTranscriptRequest, request: Request
    ) -> TranscriptRecord:
        db: ScopeDatabase = request.app.state.db
        project = await db.get_project_summary(project_id)
        if project is None:
            raise HTTPException(
                status_code=404,
                detail=ErrorEnvelope(
                    error=ErrorDetail(
                        code="PROJECT_NOT_FOUND",
                        message=f"Project '{project_id}' was not found.",
                        details={"project_id": project_id},
                    )
                ).model_dump(),
            )
        chunks = chunk_transcript(payload.raw_text)
        record, _ = await db.add_transcript(
            project_id=project_id,
            title=payload.title,
            meeting_type=payload.meeting_type,
            raw_text=payload.raw_text,
            chunks=chunks,
        )
        return record

    @app.post(
        "/projects/{project_id}/process",
        response_model=ProcessPipelineResponse,
        tags=["Pipeline"],
    )
    async def process_transcript(
        project_id: str, payload: ProcessTranscriptRequest, request: Request
    ) -> ProcessPipelineResponse:
        db: ScopeDatabase = request.app.state.db
        pipeline: MeetingToScopePipeline = request.app.state.pipeline

        project = await db.get_project_summary(project_id)
        if project is None:
            raise HTTPException(
                status_code=404,
                detail=ErrorEnvelope(
                    error=ErrorDetail(
                        code="PROJECT_NOT_FOUND",
                        message=f"Project '{project_id}' was not found.",
                        details={"project_id": project_id},
                    )
                ).model_dump(),
            )

        transcript = await db.get_transcript(payload.transcript_id)
        if transcript is None or transcript.project_id != project_id:
            raise HTTPException(
                status_code=404,
                detail=ErrorEnvelope(
                    error=ErrorDetail(
                        code="TRANSCRIPT_NOT_FOUND",
                        message=f"Transcript '{payload.transcript_id}' not found in project.",
                        details={"transcript_id": payload.transcript_id},
                    )
                ).model_dump(),
            )

        approved_baseline: SOWVersionRecord | None = None
        if transcript.meeting_type == "followup":
            if not project.approved_baseline_sow_id:
                raise HTTPException(
                    status_code=409,
                    detail=ErrorEnvelope(
                        error=ErrorDetail(
                            code="BASELINE_NOT_APPROVED",
                            message=(
                                "A human-approved baseline SOW is required before processing "
                                "a follow-up meeting transcript."
                            ),
                            details={"project_id": project_id},
                        )
                    ).model_dump(),
                )
            approved_baseline = await db.get_sow(project.approved_baseline_sow_id)

        try:
            analysis, feasibility, sow, proposal, diff_report, metrics = await pipeline.run(
                project_name=project.name,
                client_name=project.client_name,
                chunks=transcript.chunks,
                model_override=payload.model,
                approved_baseline=approved_baseline,
            )
        except Task1UnavailableError as exc:
            raise HTTPException(
                status_code=exc.status_code,
                detail=ErrorEnvelope(
                    error=ErrorDetail(
                        code="TASK1_UNAVAILABLE",
                        message=str(exc),
                        details={},
                    )
                ).model_dump(),
            ) from exc
        except Task1ContractError as exc:
            raise HTTPException(
                status_code=502,
                detail=ErrorEnvelope(
                    error=ErrorDetail(
                        code="TASK1_CONTRACT_ERROR",
                        message=str(exc),
                        details={},
                    )
                ).model_dump(),
            ) from exc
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

        saved_sow = await db.save_sow_bundle(
            project_id=project_id,
            transcript_id=transcript.transcript_id,
            model_used=str(metrics["model_used"]),
            analysis=analysis,
            feasibility=feasibility,
            sow=sow,
            proposal=proposal,
            total_input_tokens=int(metrics["total_input_tokens"]),  # type: ignore[arg-type]
            total_output_tokens=int(metrics["total_output_tokens"]),  # type: ignore[arg-type]
            estimated_cost_usd=float(metrics["estimated_cost_usd"]),  # type: ignore[arg-type]
            latency_ms=int(metrics["latency_ms"]),  # type: ignore[arg-type]
        )

        saved_diff = None
        if diff_report is not None:
            saved_diff = await db.save_change_diff(
                project_id=project_id,
                report=diff_report.model_copy(update={"followup_sow_id": saved_sow.sow_id}),
            )

        pipeline_steps = metrics["pipeline_steps"]
        assert isinstance(pipeline_steps, list)
        return ProcessPipelineResponse(
            project_id=project_id,
            sow=saved_sow,
            change_diff=saved_diff,
            pipeline_steps=pipeline_steps,
        )

    @app.post(
        "/projects/{project_id}/sows/{sow_id}/approve",
        response_model=SOWVersionRecord,
        tags=["Human Approval Gate"],
    )
    async def approve_sow(
        project_id: str,
        sow_id: str,
        payload: ApproveSOWRequest,
        request: Request,
    ) -> SOWVersionRecord:
        db: ScopeDatabase = request.app.state.db
        updated = await db.approve_sow(
            project_id=project_id,
            sow_id=sow_id,
            approver_name=payload.approver_name,
            notes=payload.notes,
        )
        if updated is None:
            raise HTTPException(
                status_code=404,
                detail=ErrorEnvelope(
                    error=ErrorDetail(
                        code="SOW_NOT_FOUND",
                        message=f"SOW '{sow_id}' was not found in project '{project_id}'.",
                        details={"project_id": project_id, "sow_id": sow_id},
                    )
                ).model_dump(),
            )
        return updated

    @app.post(
        "/projects/{project_id}/sows/{sow_id}/send",
        response_model=SOWVersionRecord,
        tags=["Human Approval Gate"],
    )
    async def mark_sow_client_ready_sent(
        project_id: str,
        sow_id: str,
        _payload: MarkSentRequest,
        request: Request,
    ) -> SOWVersionRecord:
        db: ScopeDatabase = request.app.state.db
        existing = await db.get_sow(sow_id)
        if existing is None or existing.project_id != project_id:
            raise HTTPException(
                status_code=404,
                detail=ErrorEnvelope(
                    error=ErrorDetail(
                        code="SOW_NOT_FOUND",
                        message=f"SOW '{sow_id}' was not found in project '{project_id}'.",
                        details={"project_id": project_id, "sow_id": sow_id},
                    )
                ).model_dump(),
            )

        if existing.status == "draft":
            raise HTTPException(
                status_code=409,
                detail=ErrorEnvelope(
                    error=ErrorDetail(
                        code="HUMAN_APPROVAL_REQUIRED",
                        message=(
                            "Human Approval Gate: SOW cannot be marked Client-Ready / Sent "
                            "until explicitly approved by a human reviewer."
                        ),
                        details={"sow_id": sow_id, "current_status": existing.status},
                    )
                ).model_dump(),
            )

        updated = await db.mark_sow_sent(project_id=project_id, sow_id=sow_id)
        assert updated is not None
        return updated

    return app


app = create_app()
