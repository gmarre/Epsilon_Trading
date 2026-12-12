"""Application settings, read from environment variables and the repository `.env`.

Loading settings performs no I/O on DATA_ROOT: no directory is created, listed or
checked here. Commands that need the data tree validate it themselves.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/src/noam/settings.py -> repository root
REPO_ROOT: Path = Path(__file__).resolve().parents[3]
ENV_FILE: Path = REPO_ROOT / ".env"

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]


class Settings(BaseSettings):
    """Runtime settings. Environment variables take precedence over `.env`."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    data_root: Path
    """DATA_ROOT: root of the data tree (raw/, base/, features/, runs/, db/...). Absolute."""

    db_url: str = ""
    """DB_URL: SQLAlchemy URL of the metadata database. Defaults to DATA_ROOT/db/noam.sqlite."""

    log_level: LogLevel = "INFO"
    """LOG_LEVEL: logging level."""

    @field_validator("data_root", mode="after")
    @classmethod
    def _data_root_must_be_absolute(cls, value: Path) -> Path:
        if not value.is_absolute():
            raise ValueError(f"DATA_ROOT must be an absolute path, got {str(value)!r}")
        return value

    @field_validator("db_url", mode="after")
    @classmethod
    def _default_db_url(cls, value: str, info: ValidationInfo) -> str:
        if value:
            return value
        data_root = info.data.get("data_root")
        if not isinstance(data_root, Path):
            # DATA_ROOT itself is invalid; its own error is reported.
            return value
        return f"sqlite:///{(data_root / 'db' / 'noam.sqlite').as_posix()}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings, loaded on first use."""
    return Settings()  # pyright: ignore[reportCallIssue]  # fields come from the environment
