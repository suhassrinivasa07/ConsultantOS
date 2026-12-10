"""Configuration settings for Task 1: Knowledge Brain."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

SERVICE_DIR = Path(__file__).resolve().parent.parent
WORKSPACE_ROOT = SERVICE_DIR.parent


def _resolve_path(raw_path: str, default_relative: str) -> Path:
    """Resolve relative paths against workspace root so Task 1 works from any cwd."""
    candidate = Path(raw_path) if raw_path else WORKSPACE_ROOT / default_relative
    if not candidate.is_absolute():
        candidate = WORKSPACE_ROOT / candidate
    return candidate


def _load_root_dotenv() -> None:
    """Load root .env when Task 1 is started directly (e.g., pytest or uvicorn)."""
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


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings for the Knowledge Brain service."""

    service_name: str
    version: str
    host: str
    port: int
    db_path: Path
    sitemap_url: str
    crawl_concurrency: int
    crawl_delay_seconds: float
    crawl_timeout_seconds: float
    crawl_max_retries: int
    default_model: str
    smart_model: str
    anthropic_api_key: str

    @property
    def anthropic_configured(self) -> bool:
        """Return True when a non-placeholder Anthropic API key is configured."""
        key = self.anthropic_api_key.strip()
        return bool(key and key != "your_anthropic_api_key_here")


def load_settings() -> Settings:
    """Build Settings from environment variables and defaults."""
    _load_root_dotenv()
    return Settings(
        service_name="task1-knowledge-brain",
        version="1.0.0",
        host=os.environ.get("TASK1_HOST", "127.0.0.1"),
        port=int(os.environ.get("TASK1_PORT", "8001")),
        db_path=_resolve_path(
            os.environ.get("TASK1_DB_PATH", ""),
            "task1-knowledge-brain/data/knowledge_brain.db",
        ),
        sitemap_url=os.environ.get(
            "TASK1_SITEMAP_URL",
            "https://support.brilliantdirectories.com/support/sitemap.xml",
        ),
        crawl_concurrency=max(1, int(os.environ.get("TASK1_CRAWL_CONCURRENCY", "2"))),
        crawl_delay_seconds=max(0.0, float(os.environ.get("TASK1_CRAWL_DELAY_SECONDS", "0.5"))),
        crawl_timeout_seconds=float(os.environ.get("TASK1_CRAWL_TIMEOUT_SECONDS", "20.0")),
        crawl_max_retries=int(os.environ.get("TASK1_CRAWL_MAX_RETRIES", "3")),
        default_model=os.environ.get("CLAUDE_DEFAULT_MODEL", "claude-haiku-4-5-20251001"),
        smart_model=os.environ.get("CLAUDE_SMART_MODEL", "claude-sonnet-4-6"),
        anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY", ""),
    )
