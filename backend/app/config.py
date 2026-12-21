"""Runtime configuration for MailBook via MAILBOOK_* environment variables."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parent.parent


def _default_static_dir() -> Path | None:
    candidate = BACKEND_ROOT.parent / "frontend" / "dist"
    return candidate if (candidate / "index.html").is_file() else None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="MAILBOOK_",
        env_file=(".env", "../.env"),
        extra="ignore",
    )

    data_dir: Path = BACKEND_ROOT / "data"
    database_url: str | None = None
    encryption_key: str | None = None

    # Hybrid AI (Gemini API with local NLP fallback)
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"

    # Google Gmail OAuth 2.0
    google_client_id: str | None = None
    google_client_secret: str | None = None
    google_redirect_uri: str = "http://localhost:8000/api/v1/accounts/gmail/callback"

    frontend_url: str = "http://localhost:5173"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173", "http://127.0.0.1:5173"])
    static_dir: Path | None = Field(default_factory=_default_static_dir)

    max_upload_mb: int = Field(default=512, gt=0)
    sync_fetch_limit: int = Field(default=60, ge=5, le=500)

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        self.data_dir.mkdir(parents=True, exist_ok=True)
        db_file = (self.data_dir / "mailbook.db").resolve().as_posix()
        return f"sqlite+aiosqlite:///{db_file}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
