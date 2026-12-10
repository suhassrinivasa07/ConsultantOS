"""Unit, integration, and failure-mode tests for Task 1 Phase 2 intelligence."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import httpx
import pytest

from app.chunker import build_article_chunks
from app.config import Settings
from app.main import create_app
from app.models import ArticleImage, ArticleSection
from app.rag import LLMGenerationResult
from app.retriever import HashedTrigramEmbeddingFunction
from app.vision import VisionAnalysisResult

# Minimal valid 1x1 transparent PNG bytes.
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)


def _make_settings(tmp_path: Path, *, api_key: str = "sk-ant-test") -> Settings:
    return Settings(
        service_name="task1-knowledge-brain",
        version="1.0.0",
        host="127.0.0.1",
        port=8001,
        db_path=tmp_path / "kb.db",
        chroma_dir=tmp_path / "chroma",
        sitemap_url="https://mock.bd/support/sitemap.xml",
        crawl_concurrency=2,
        crawl_delay_seconds=0.0,
        crawl_timeout_seconds=5.0,
        crawl_max_retries=1,
        default_model="claude-haiku-4-5-20251001",
        smart_model="claude-sonnet-4-6",
        anthropic_api_key=api_key,
    )


class FakeVisionBackend:
    """Deterministic mock for Claude Vision that counts invocation frequency."""

    def __init__(self) -> None:
        self.calls: int = 0

    async def describe_image(
        self,
        *,
        image_bytes: bytes,
        media_type: str,
        article_title: str,
        alt_text: str,
        surrounding_text: str,
        model: str,
    ) -> VisionAnalysisResult:
        self.calls += 1
        return VisionAnalysisResult(
            summary=f"UI screenshot showing 'Display on Public Profile' checkbox unchecked for {alt_text or article_title}.",
            model_used=model,
            input_tokens=120,
            output_tokens=30,
        )


class FakeRAGBackend:
    """Deterministic mock for Claude grounded RAG JSON generation."""

    def __init__(self) -> None:
        self.calls: int = 0

    async def generate_grounded_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str,
    ) -> LLMGenerationResult:
        self.calls += 1
        lowered = user_prompt.lower()
        if "phone" in lowered and "display on public profile" in lowered:
            payload = {
                "abstained": False,
                "abstention_reason": None,
                "confidence": "high",
                "answer": "Uncheck the 'Display on Public Profile' checkbox for phone_number in Form Manager.",
                "cited_indices": [1],
            }
        elif "solana" in lowered and "verified expert answer" in lowered:
            payload = {
                "abstained": False,
                "abstention_reason": None,
                "confidence": "high",
                "answer": "No native Solana crypto staking exists; use custom webhooks or Stripe Billing.",
                "cited_indices": [1],
            }
        else:
            payload = {
                "abstained": True,
                "abstention_reason": "Evidence does not support answering this question.",
                "confidence": "none",
                "answer": "",
                "cited_indices": [],
            }
        return LLMGenerationResult(
            raw_text=json.dumps(payload),
            model_used=model,
            input_tokens=450,
            output_tokens=65,
        )


def test_chunker_binds_sections_and_screenshots() -> None:
    long_para = " ".join(["Brilliant Directories supports custom form fields."] * 35)
    sections = [
        ArticleSection(heading="Form Manager Visibility", text=long_para),
        ArticleSection(heading="Saving Changes", text="Click Save Changes at the bottom."),
    ]
    images = [
        ArticleImage(
            image_url="https://mock.bd/img/form-toggle.png",
            image_hash="sha256:abc",
            alt_text="Visibility toggle",
            surrounding_text="Section: Form Manager Visibility | Uncheck Show on Profile",
            vision_summary="Checkbox labeled Show on Profile is unchecked.",
        ),
        ArticleImage(
            image_url="https://mock.bd/img/footer-note.png",
            image_hash="sha256:def",
            alt_text="Footer screenshot",
            surrounding_text="Unrelated caption",
            vision_summary="Confirmation toast shown.",
        ),
    ]
    chunks = build_article_chunks(
        article_id="art_123",
        url="https://mock.bd/support/solutions/articles/123",
        title="Hide Member Phone",
        sections=sections,
        images=images,
        max_chars=500,
        overlap_chars=80,
    )
    assert len(chunks) >= 4
    assert "Checkbox labeled Show on Profile is unchecked." in chunks[0].text
    assert chunks[0].image_urls == ["https://mock.bd/img/form-toggle.png"]
    assert chunks[-1].section_heading == "Screenshots & Visual Walkthrough"


@pytest.mark.asyncio
async def test_vision_cache_deduplicates_images_and_rag_soft_delete(tmp_path: Path) -> None:
    phase = {"step": 1}
    url_phone = "https://mock.bd/support/solutions/articles/10-hide-phone"
    url_email = "https://mock.bd/support/solutions/articles/20-email-accounts"
    shared_img = "https://mock.bd/img/shared-settings.png"

    def origin(request: httpx.Request) -> httpx.Response:
        target = str(request.url)
        if target.endswith("sitemap.xml"):
            urls = [url_phone, url_email] if phase["step"] == 1 else [url_email]
            locs = "".join(f"<url><loc>{u}</loc></url>" for u in urls)
            return httpx.Response(
                200,
                text=f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{locs}</urlset>',
            )
        if target == url_phone:
            return httpx.Response(
                200,
                text=(
                    "<html><body><article><h1 class='heading'>Hide Member Phone</h1>"
                    "<div class='article-body'><h2>Form Manager</h2>"
                    "<p>Open Form Manager and uncheck Display on Public Profile for phone_number.</p>"
                    f"<img src='{shared_img}' alt='Form toggle'/>"
                    "</div></article></body></html>"
                ),
            )
        if target == url_email:
            return httpx.Response(
                200,
                text=(
                    "<html><body><article><h1 class='heading'>Email Accounts</h1>"
                    "<div class='article-body'><h2>Create Mailbox</h2>"
                    "<p>Create domain mailboxes under Emails section.</p>"
                    f"<img src='{shared_img}' alt='Email settings'/>"
                    "</div></article></body></html>"
                ),
            )
        if target == shared_img:
            return httpx.Response(200, content=PNG_1X1, headers={"Content-Type": "image/png"})
        return httpx.Response(404)

    vision = FakeVisionBackend()
    rag = FakeRAGBackend()
    app = create_app(
        settings=_make_settings(tmp_path),
        client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(origin)),
        vision_backend=vision,
        rag_backend=rag,
        embedding_function=HashedTrigramEmbeddingFunction(),
        base_backoff_seconds=0.01,
    )

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as api:
            sync1 = await api.post("/crawl/sync?wait=true", json={"analyze_images": True})
            assert sync1.status_code == 202
            # Both articles share the same image URL/hash -> Claude Vision called ONLY ONCE.
            assert vision.calls == 1

            health = (await api.get("/health")).json()
            assert health["stats"]["active_articles"] == 2
            assert health["stats"]["total_chunks"] >= 2
            assert health["stats"]["analyzed_images"] == 1

            # Grounded query returns citations + screenshot reference.
            q1 = await api.post(
                "/query",
                json={
                    "question": "How do I hide phone numbers on member public profiles?",
                    "caller_service": "task2-inbox-agent",
                },
            )
            assert q1.status_code == 200
            body1 = q1.json()
            assert body1["abstained"] is False
            assert body1["confidence"] == "high"
            assert len(body1["citations"]) == 1
            assert body1["citations"][0]["url"] == url_phone
            assert len(body1["images"]) == 1
            assert body1["images"][0]["image_url"] == shared_img

            # Full sync removes url_phone -> soft-deleted articles must NEVER appear in answers.
            phase["step"] = 2
            await api.post("/crawl/sync?wait=true", json={})

            q2 = await api.post(
                "/query",
                json={"question": "How do I hide phone numbers on member public profiles?"},
            )
            assert q2.status_code == 200
            body2 = q2.json()
            assert body2["abstained"] is True
            assert body2["citations"] == []


@pytest.mark.asyncio
async def test_abstention_auto_escalation_and_resolution_memory_loop(tmp_path: Path) -> None:
    app = create_app(
        settings=_make_settings(tmp_path),
        rag_backend=FakeRAGBackend(),
        embedding_function=HashedTrigramEmbeddingFunction(),
    )

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as api:
            question = "Does Brilliant Directories support native Solana crypto staking?"
            q1 = await api.post(
                "/query",
                json={
                    "question": question,
                    "caller_service": "task3-meeting-to-scope",
                    "create_escalation_on_abstain": True,
                },
            )
            assert q1.status_code == 200
            b1 = q1.json()
            assert b1["abstained"] is True
            assert b1["confidence"] == "none"
            assert b1["escalation_id"] is not None
            esc_id = b1["escalation_id"]

            open_list = (await api.get("/escalations?status=open")).json()
            assert open_list["total"] == 1
            assert open_list["items"][0]["escalation_id"] == esc_id

            # Expert resolves escalation -> flows back into hybrid retriever memory.
            res = await api.post(
                f"/escalations/{esc_id}/resolve",
                json={
                    "expert_name": "Alex Rivera",
                    "answer": "No native Solana staking exists; recommend custom webhooks or Stripe Billing.",
                    "notes": "Verified with product engineering.",
                },
            )
            assert res.status_code == 200
            assert res.json()["status"] == "resolved"
            assert res.json()["memory_version"] == 1

            # Next query retrieves the verified human escalation memory.
            q2 = await api.post("/query", json={"question": question})
            assert q2.status_code == 200
            b2 = q2.json()
            assert b2["abstained"] is False
            assert b2["citations"][0]["source_type"] == "escalation_memory"
            assert b2["citations"][0]["article_id"] == esc_id


@pytest.mark.asyncio
async def test_failure_modes_missing_key_and_missing_escalation(tmp_path: Path) -> None:
    url1 = "https://mock.bd/support/solutions/articles/1-billing"

    def origin(request: httpx.Request) -> httpx.Response:
        if str(request.url).endswith("sitemap.xml"):
            return httpx.Response(
                200,
                text=f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>{url1}</loc></url></urlset>',
            )
        return httpx.Response(
            200,
            text="<html><body><article><h1>Billing</h1><p>Configure Stripe billing gateway.</p></article></body></html>",
        )

    app = create_app(
        settings=_make_settings(tmp_path, api_key=""),
        client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(origin)),
        embedding_function=HashedTrigramEmbeddingFunction(),
        base_backoff_seconds=0.01,
    )

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as api:
            await api.post("/crawl/sync?wait=true", json={"analyze_images": False})

            # Missing API key returns structured 503 ErrorEnvelope when evidence matches.
            q = await api.post("/query", json={"question": "How do I configure Stripe billing?"})
            assert q.status_code == 503
            assert q.json()["error"]["code"] == "LLM_NOT_CONFIGURED"

            # Unknown escalation returns structured 404 ErrorEnvelope.
            miss = await api.post(
                "/escalations/esc_missing/resolve",
                json={"expert_name": "Sam", "answer": "Test answer"},
            )
            assert miss.status_code == 404
            assert miss.json()["error"]["code"] == "ESCALATION_NOT_FOUND"
