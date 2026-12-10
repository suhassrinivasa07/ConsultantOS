"""Unit, integration, and failure-mode tests for Task 3 Meeting-to-Scope."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from app.agents import LLMOutput, chunk_transcript
from app.config import SERVICE_DIR, Settings
from app.main import create_app
from app.models import Task1Citation, Task1HealthResponse, Task1QueryResponse
from app.task1_client import Task1UnavailableError


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        service_name="task3-meeting-to-scope",
        version="1.0.0",
        host="127.0.0.1",
        port=8003,
        db_path=tmp_path / "meeting_scope.db",
        transcripts_dir=SERVICE_DIR / "transcripts",
        task1_api_url="http://127.0.0.1:8001",
        task1_timeout_seconds=5.0,
        default_model="claude-haiku-4-5-20251001",
        smart_model="claude-sonnet-4-6",
        anthropic_api_key="sk-ant-test",
    )


class FakeTask1Client:
    """Deterministic mock of Task 1 HTTP API for Task 3 pipeline tests."""

    def __init__(self) -> None:
        self.offline: bool = False
        self.force_abstain: bool = False
        self.queries: list[str] = []

    async def check_health(self) -> Task1HealthResponse:
        if self.offline:
            raise Task1UnavailableError("Connection refused", 503)
        return Task1HealthResponse(
            status="ok",
            service="task1-knowledge-brain",
            version="1.0.0",
            timestamp="2026-12-10T12:00:00Z",
        )

    async def query_knowledge(
        self,
        *,
        question: str,
        model: str | None = None,
        top_k: int = 5,
    ) -> Task1QueryResponse:
        self.queries.append(question)
        if self.offline:
            raise Task1UnavailableError("Cannot reach Task 1 at http://127.0.0.1:8001", 503)

        lowered = question.lower()
        if self.force_abstain or "oregon veterinary board" in lowered or "mobile app" in lowered:
            return Task1QueryResponse(
                answer="No verifiable documentation found for this external integration.",
                abstained=True,
                abstention_reason="Not part of Brilliant Directories built-in docs.",
                confidence="none",
                citations=[],
                images=[],
                model_used=model or "claude-haiku-4-5-20251001",
                latency_ms=35,
            )

        return Task1QueryResponse(
            answer="Supported natively via Brilliant Directories Form Manager / Admin Settings.",
            abstained=False,
            abstention_reason=None,
            confidence="high",
            citations=[
                Task1Citation(
                    article_id="art_10",
                    url="https://support.brilliantdirectories.com/support/solutions/articles/10-hide-phone",
                    title="Hide Member Phone Numbers",
                    section_heading="Form Manager",
                    snippet="Uncheck Display on Public Profile.",
                    relevance_score=0.91,
                    source_type="article",
                )
            ],
            images=[],
            model_used=model or "claude-haiku-4-5-20251001",
            latency_ms=80,
        )


class FakeScopeLLM:
    """Deterministic mock implementing Agents 1, 2, 3, and 4 JSON outputs."""

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
        max_tokens: int,
    ) -> LLMOutput:
        if "Agent 1 (Transcript Analyst)" in system_prompt:
            is_followup = "Meeting 1B" in user_prompt or "REMOVE the real-time Oregon" in user_prompt
            if is_followup:
                payload = {
                    "summary": "Follow-up meeting updating lead radius, adding Spanish localization, removing state board API, and requesting native mobile apps.",
                    "requirements": [
                        {
                            "req_key": "hide_personal_phone",
                            "title": "Hide personal mobile on public profile",
                            "description": "Keep personal phone hidden publicly via Form Manager.",
                            "speaker": "Dr. Maya",
                            "timestamp_ref": "00:00:32",
                            "priority": "must_have",
                        },
                        {
                            "req_key": "zip_lead_matching",
                            "title": "Tiered zip-code lead matching (15 / 50 miles)",
                            "description": "Modify matching radius to 15 miles for Free and 50 miles for Paid Featured.",
                            "speaker": "Jordan",
                            "timestamp_ref": "00:01:20",
                            "priority": "must_have",
                        },
                        {
                            "req_key": "spanish_localization",
                            "title": "Spanish multi-language text labels",
                            "description": "Translate public UI labels and signup prompts into Spanish.",
                            "speaker": "Dr. Maya",
                            "timestamp_ref": "00:01:55",
                            "priority": "should_have",
                        },
                        {
                            "req_key": "native_mobile_app",
                            "title": "Native iOS and Android mobile app",
                            "description": "Build native mobile app with push notifications and offline maps.",
                            "speaker": "Jordan",
                            "timestamp_ref": "00:02:30",
                            "priority": "nice_to_have",
                        },
                    ],
                    "ambiguities": [],
                    "open_questions": ["Confirm whether mobile app should be quoted as separate Phase 2."],
                }
            else:
                payload = {
                    "summary": "Discovery call for VetCare directory covering profile privacy, email setup, zip lead matching, and Oregon Board API.",
                    "requirements": [
                        {
                            "req_key": "hide_personal_phone",
                            "title": "Hide personal mobile on public profile",
                            "description": "Hide personal phone field on public listings while keeping in admin CRM.",
                            "speaker": "Dr. Maya",
                            "timestamp_ref": "00:00:32",
                            "priority": "must_have",
                        },
                        {
                            "req_key": "oregon_board_api",
                            "title": "Oregon Veterinary Board API verification badge",
                            "description": "Call Oregon Veterinary Board REST API on signup to verify license.",
                            "speaker": "Jordan",
                            "timestamp_ref": "00:02:38",
                            "priority": "must_have",
                        },
                    ],
                    "ambiguities": [
                        {
                            "topic": "Photo limit",
                            "question": "Are Paid Featured clinics unlimited or capped at 15 photos?",
                            "reason": "Founder left cap undecided.",
                        }
                    ],
                    "open_questions": ["Confirm photo upload limit for Paid Featured tier."],
                }
            return LLMOutput(raw_text=json.dumps(payload), model_used=model, input_tokens=300, output_tokens=150)

        if "Agent 2 (Product Feasibility Analyst)" in system_prompt:
            lowered = user_prompt.lower()
            if "task1_abstained: true" in lowered:
                cls = (
                    "CUSTOM_DEV_REQUIRED"
                    if "oregon" in lowered or "native mobile app" in lowered
                    else "BUILT_IN_SETTING"
                )
                payload = {
                    "classification": cls,
                    "rationale": "Task 1 abstained; requires custom development or clarification.",
                    "recommended_approach": "Build custom webhook/widget or clarify scope.",
                }
            else:
                payload = {
                    "classification": "BUILT_IN_SETTING",
                    "rationale": "Verified via Task 1 Knowledge Brain citation.",
                    "recommended_approach": "Configure native Form Manager / Admin setting.",
                }
            return LLMOutput(raw_text=json.dumps(payload), model_used=model, input_tokens=200, output_tokens=80)

        if "Agent 3 (Scope & Estimation Architect)" in system_prompt:
            is_followup = "spanish_localization" in user_prompt
            estimates = (
                [
                    {
                        "req_key": "hide_personal_phone",
                        "title": "Configure Form Manager phone visibility",
                        "classification": "BUILT_IN_SETTING",
                        "hours_low": 1.0,
                        "hours_likely": 2.0,
                        "hours_high": 3.0,
                        "assumptions": "Built-in Form Manager setting.",
                    },
                    {
                        "req_key": "zip_lead_matching",
                        "title": "Tiered lead radius setup (15/50 mi)",
                        "classification": "BUILT_IN_SETTING",
                        "hours_low": 2.0,
                        "hours_likely": 3.0,
                        "hours_high": 4.0,
                        "assumptions": "Configured per membership tier.",
                    },
                    {
                        "req_key": "spanish_localization",
                        "title": "Spanish Text Labels setup",
                        "classification": "BUILT_IN_SETTING",
                        "hours_low": 2.0,
                        "hours_likely": 4.0,
                        "hours_high": 6.0,
                        "assumptions": "Client provides verified Spanish copy.",
                    },
                ]
                if is_followup
                else [
                    {
                        "req_key": "hide_personal_phone",
                        "title": "Configure Form Manager phone visibility",
                        "classification": "BUILT_IN_SETTING",
                        "hours_low": 1.0,
                        "hours_likely": 2.0,
                        "hours_high": 3.0,
                        "assumptions": "Built-in Form Manager setting.",
                    },
                    {
                        "req_key": "oregon_board_api",
                        "title": "Custom Oregon Veterinary Board API integration",
                        "classification": "CUSTOM_DEV_REQUIRED",
                        "hours_low": 10.0,
                        "hours_likely": 14.0,
                        "hours_high": 20.0,
                        "assumptions": "Assumes board API credentials are provided.",
                    },
                ]
            )
            payload = {
                "objectives": ["Launch VetCare Regional Directory"],
                "deliverables": ["Configured BD instance and QA sign-off"],
                "explicit_exclusions": ["Native iOS/Android mobile apps"],
                "acceptance_criteria": ["Hidden personal mobile verified on public profile"],
                "estimates": estimates,
            }
            return LLMOutput(raw_text=json.dumps(payload), model_used=model, input_tokens=400, output_tokens=200)

        if "Agent 4 (Change Control" in system_prompt:
            payload = {
                "summary": "Removed Oregon Board API (-14h), modified lead radius (+3h), added Spanish labels (+4h), flagged native mobile app as OUT_OF_SCOPE.",
                "items": [
                    {
                        "change_type": "REMOVED",
                        "req_key": "oregon_board_api",
                        "title": "Oregon Veterinary Board API badge",
                        "impact_summary": "Removed from Phase 1 per founder request.",
                        "hours_delta_likely": -14.0,
                        "recommended_action": "Remove from Phase 1 billing.",
                    },
                    {
                        "change_type": "MODIFIED",
                        "req_key": "zip_lead_matching",
                        "title": "Tiered 15/50 mile lead radius",
                        "impact_summary": "Changed from flat 25 miles to tier-based radius.",
                        "hours_delta_likely": 3.0,
                        "recommended_action": "Update membership tier lead settings.",
                    },
                    {
                        "change_type": "ADDED",
                        "req_key": "spanish_localization",
                        "title": "Spanish multi-language text labels",
                        "impact_summary": "New localization scope added.",
                        "hours_delta_likely": 4.0,
                        "recommended_action": "Add Text Labels configuration task.",
                    },
                    {
                        "change_type": "OUT_OF_SCOPE",
                        "req_key": "native_mobile_app",
                        "title": "Native iOS/Android mobile app",
                        "impact_summary": "Outside Brilliant Directories web platform.",
                        "hours_delta_likely": 0.0,
                        "recommended_action": "Quote as separate Phase 2 engagement.",
                    },
                ],
                "revised_proposal_markdown": "# Revised Change Order\nNet reduction of 7.0 likely hours.",
            }
            return LLMOutput(raw_text=json.dumps(payload), model_used=model, input_tokens=350, output_tokens=180)

        payload = {
            "executive_summary": "Phased delivery leveraging Brilliant Directories native settings.",
            "timeline_weeks": 2,
            "recommended_phases": ["Phase 1: Core Config", "Phase 2: Custom Integrations & QA"],
            "open_questions_for_client": ["Confirm photo upload limit for Paid Featured tier."],
            "client_ready_markdown": "# VetCare Proposal\nConfigured native settings + scoped integrations.",
        }
        return LLMOutput(raw_text=json.dumps(payload), model_used=model, input_tokens=250, output_tokens=120)


def test_transcript_chunking_preserves_speakers_and_timestamps() -> None:
    lines = [
        f"[00:{i:02d}:00] Speaker{i % 2}: Requirement discussion point number {i} with detailed context."
        for i in range(40)
    ]
    chunks = chunk_transcript("\n".join(lines), max_chars=500)
    assert len(chunks) >= 3
    assert chunks[0].timestamp_start == "00:00:00"
    assert set(chunks[0].speakers) == {"Speaker0", "Speaker1"}
    assert all(c.text for c in chunks)


@pytest.mark.asyncio
async def test_full_4agent_pipeline_approval_gate_and_followup_diff(tmp_path: Path) -> None:
    fake_t1 = FakeTask1Client()
    app = create_app(
        settings=_make_settings(tmp_path),
        task1_client=fake_t1,
        llm_backend=FakeScopeLLM(),
    )

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as api:
            seed = await api.post("/transcripts/seed-samples")
            assert seed.status_code == 201
            assert seed.json()["created_projects"] == 3
            assert seed.json()["created_transcripts"] == 4

            projects = (await api.get("/projects")).json()
            vetcare = next(p for p in projects["items"] if "VetCare" in p["name"])
            pid = vetcare["project_id"]

            detail = (await api.get(f"/projects/{pid}")).json()
            disc = next(t for t in detail["transcripts"] if t["meeting_type"] == "discovery")
            foll = next(t for t in detail["transcripts"] if t["meeting_type"] == "followup")

            # Follow-up MUST be blocked until a human approves a baseline SOW.
            blocked_foll = await api.post(
                f"/projects/{pid}/process",
                json={"transcript_id": foll["transcript_id"]},
            )
            assert blocked_foll.status_code == 409
            assert blocked_foll.json()["error"]["code"] == "BASELINE_NOT_APPROVED"

            # Process discovery meeting 1A through all 4 agents.
            proc1 = await api.post(
                f"/projects/{pid}/process",
                json={"transcript_id": disc["transcript_id"]},
            )
            assert proc1.status_code == 200
            p1 = proc1.json()
            sow1 = p1["sow"]
            assert sow1["status"] == "draft"
            assert sow1["sow"]["total_hours_likely"] == 16.0
            assert sow1["feasibility"][0]["classification"] == "BUILT_IN_SETTING"
            assert sow1["feasibility"][1]["classification"] == "CUSTOM_DEV_REQUIRED"
            assert len(fake_t1.queries) == 2

            # Sending unapproved draft MUST fail with 409 HUMAN_APPROVAL_REQUIRED.
            blocked_send = await api.post(f"/projects/{pid}/sows/{sow1['sow_id']}/send", json={})
            assert blocked_send.status_code == 409
            assert blocked_send.json()["error"]["code"] == "HUMAN_APPROVAL_REQUIRED"

            # Human approves baseline SOW -> unlocks send + follow-up diffing.
            approve = await api.post(
                f"/projects/{pid}/sows/{sow1['sow_id']}/approve",
                json={"approver_name": "Suhas S", "notes": "Approved baseline"},
            )
            assert approve.status_code == 200
            assert approve.json()["status"] == "approved"

            sent = await api.post(f"/projects/{pid}/sows/{sow1['sow_id']}/send", json={})
            assert sent.status_code == 200
            assert sent.json()["status"] == "client_ready_sent"

            # Process follow-up meeting 1B against human-approved baseline.
            proc2 = await api.post(
                f"/projects/{pid}/process",
                json={"transcript_id": foll["transcript_id"]},
            )
            assert proc2.status_code == 200
            diff = proc2.json()["change_diff"]
            assert diff is not None
            assert diff["baseline_sow_id"] == sow1["sow_id"]
            assert diff["added_count"] == 1
            assert diff["modified_count"] == 1
            assert diff["removed_count"] == 1
            assert diff["out_of_scope_count"] == 1
            assert diff["hours_delta_likely"] == -7.0


@pytest.mark.asyncio
async def test_task1_offline_and_abstention_safety_guard(tmp_path: Path) -> None:
    fake_t1 = FakeTask1Client()
    app = create_app(
        settings=_make_settings(tmp_path),
        task1_client=fake_t1,
        llm_backend=FakeScopeLLM(),
    )

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as api:
            proj = (
                await api.post(
                    "/projects",
                    json={"name": "Test Guard", "client_name": "Client", "description": "Test"},
                )
            ).json()
            pid = proj["project_id"]
            trn = (
                await api.post(
                    f"/projects/{pid}/transcripts",
                    json={
                        "title": "Abstention Test",
                        "meeting_type": "discovery",
                        "raw_text": "[00:00:10] Client: Can you integrate custom blockchain smart contracts?",
                    },
                )
            ).json()

            # When Task 1 abstains, Agent 2 guard prevents claiming BUILT_IN_SETTING.
            fake_t1.force_abstain = True
            proc = await api.post(
                f"/projects/{pid}/process", json={"transcript_id": trn["transcript_id"]}
            )
            assert proc.status_code == 200
            assert proc.json()["sow"]["feasibility"][0]["classification"] == "NEEDS_CLARIFICATION"

            # When Task 1 is offline, /health degrades cleanly and /process returns 503.
            fake_t1.offline = True
            health = (await api.get("/health")).json()
            assert health["task1_reachable"] is False

            fail = await api.post(
                f"/projects/{pid}/process", json={"transcript_id": trn["transcript_id"]}
            )
            assert fail.status_code == 503
            assert fail.json()["error"]["code"] == "TASK1_UNAVAILABLE"
