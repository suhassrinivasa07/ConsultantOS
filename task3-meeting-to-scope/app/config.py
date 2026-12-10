"""Configuration settings for Task 3: Meeting to Scope."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

SERVICE_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_ROOT = SERVICE_DIR.parent


def _resolve_path(raw_path: str, default_relative: str) -> Path:
    candidate = Path(raw_path) if raw_path else WORKSPACE_ROOT / default_relative
    if not candidate.is_absolute():
        candidate = WORKSPACE_ROOT / candidate
    return candidate


def _load_root_dotenv() -> None:
    env_path = WORKSPACE_ROOT / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if not os.environ.get(key):
            os.environ[key] = value


MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "claude-haiku-4-5-20251001": (0.80, 4.00),
    "claude-3-5-haiku-20241022": (0.80, 4.00),
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-sonnet-4-5-20250929": (3.00, 15.00),
}


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    """Estimate USD token cost for a Claude API call."""
    in_rate, out_rate = MODEL_PRICING_PER_1M.get(model, (1.00, 5.00))
    return round((input_tokens / 1_000_000) * in_rate + (output_tokens / 1_000_000) * out_rate, 6)


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings for the Meeting-to-Scope service."""

    service_name: str
    version: str
    host: str
    port: int
    db_path: Path
    transcripts_dir: Path
    task1_api_url: str
    task1_timeout_seconds: float
    default_model: str
    smart_model: str
    anthropic_api_key: str

    @property
    def anthropic_configured(self) -> bool:
        key = self.anthropic_api_key.strip()
        return bool(key and key != "your_anthropic_api_key_here")


def load_settings() -> Settings:
    """Build Settings from environment variables and defaults."""
    _load_root_dotenv()
    return Settings(
        service_name="task3-meeting-to-scope",
        version="1.0.0",
        host=os.environ.get("TASK3_HOST", "127.0.0.1"),
        port=int(os.environ.get("TASK3_PORT", "8003")),
        db_path=_resolve_path(
            os.environ.get("TASK3_DB_PATH", ""),
            "task3-meeting-to-scope/data/meeting_scope.db",
        ),
        transcripts_dir=SERVICE_DIR / "transcripts",
        task1_api_url=os.environ.get("TASK1_API_URL", "http://localhost:8001").rstrip("/"),
        task1_timeout_seconds=float(os.environ.get("TASK1_TIMEOUT_SECONDS", "20.0")),
        default_model=os.environ.get("CLAUDE_DEFAULT_MODEL", "claude-haiku-4-5-20251001"),
        smart_model=os.environ.get("CLAUDE_SMART_MODEL", "claude-sonnet-4-6"),
        anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY", ""),
    )
