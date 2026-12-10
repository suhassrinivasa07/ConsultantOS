"""HTTP-only client communicating exclusively with Task 1 (Knowledge Brain)."""

from __future__ import annotations

from typing import Protocol

import httpx
from pydantic import ValidationError

from app.models import Task1HealthResponse, Task1QueryResponse


class Task1UnavailableError(Exception):
    """Raised when Task 1 cannot be reached or returns 5xx."""

    def __init__(self, message: str, status_code: int = 503) -> None:
        super().__init__(message)
        self.status_code = status_code


class Task1ContractError(Exception):
    """Raised when Task 1 returns malformed JSON or violates API_CONTRACT.md."""


class ITask1Client(Protocol):
    async def check_health(self) -> Task1HealthResponse: ...

    async def query_knowledge(
        self,
        *,
        question: str,
        model: str | None = None,
        top_k: int = 5,
    ) -> Task1QueryResponse: ...


class HttpTask1Client:
    """Strictly typed async HTTP client talking only to Task 1's documented REST API."""

    def __init__(self, base_url: str, timeout_seconds: float = 20.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds

    async def check_health(self) -> Task1HealthResponse:
        payload = await self._request_json("GET", "/health")
        try:
            return Task1HealthResponse.model_validate(payload)
        except ValidationError as exc:
            raise Task1ContractError(f"Task 1 /health schema mismatch: {exc}") from exc

    async def query_knowledge(
        self,
        *,
        question: str,
        model: str | None = None,
        top_k: int = 5,
    ) -> Task1QueryResponse:
        payload = await self._request_json(
            "POST",
            "/query",
            json_body={
                "question": question,
                "top_k": top_k,
                "model": model,
                "include_images": False,
                "caller_service": "task3-meeting-to-scope",
                "create_escalation_on_abstain": False,
            },
        )
        try:
            return Task1QueryResponse.model_validate(payload)
        except ValidationError as exc:
            raise Task1ContractError(f"Task 1 /query schema mismatch: {exc}") from exc

    async def _request_json(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, object] | None = None,
    ) -> object:
        url = f"{self.base_url}{path}"
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.request(method, url, json=json_body)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise Task1UnavailableError(
                f"Cannot reach Task 1 Knowledge Brain at {self.base_url}: {exc}",
                status_code=503,
            ) from exc

        if response.status_code >= 400:
            raise Task1UnavailableError(
                f"Task 1 returned HTTP {response.status_code} on {path}: {response.text[:250]}",
                status_code=503 if response.status_code >= 500 else response.status_code,
            )

        try:
            return response.json()
        except ValueError as exc:
            raise Task1ContractError(f"Task 1 returned non-JSON body on {path}.") from exc
