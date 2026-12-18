"""Application settings, read from environment variables and the repository `.env`.

Loading settings performs no I/O on DATA_ROOT: no directory is created, listed or
checked here. Commands that need the data tree validate it themselves.
"""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, ValidationInfo, field_validator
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

    # --- Data ingestion (kit S1). Secrets are SecretStr: never shown in repr or logs.
    data_start_date: date = date(2017, 1, 1)
    """DATA_START_DATE: first date of the raw history (Massive Developer = 10 rolling years)."""

    massive_api_key: SecretStr | None = None
    """MASSIVE_API_KEY: Massive REST API key."""

    massive_s3_access_key: SecretStr | None = None
    """MASSIVE_S3_ACCESS_KEY: Massive flat files (S3) access key id."""

    massive_s3_secret_key: SecretStr | None = None
    """MASSIVE_S3_SECRET_KEY: Massive flat files (S3) secret access key."""

    massive_s3_endpoint: str = "https://files.massive.com"
    massive_s3_bucket: str = "flatfiles"
    massive_api_base: str = "https://api.massive.com"

    sec_user_agent: SecretStr | None = None
    """SEC_USER_AGENT: name and e-mail required by SEC EDGAR (personal data: kept secret)."""

    # --- Machine (DEPLOIEMENT_VPS, DEP-01)
    noam_workers: int | None = Field(None, ge=1)
    """NOAM_WORKERS: most processes of the parallel data commands when `--workers` is not
    given. The threads of each process: POLARS_MAX_THREADS, read by Polars itself."""

    noam_cors_origins: str = ""
    """NOAM_CORS_ORIGINS: browser origins allowed by the API besides localhost, comma-separated
    (the Flutter dev server on the VPS). Empty by default."""

    @property
    def cors_origins(self) -> tuple[str, ...]:
        return tuple(o.strip().rstrip("/") for o in self.noam_cors_origins.split(",") if o.strip())

    @field_validator(
        "massive_api_key",
        "massive_s3_access_key",
        "massive_s3_secret_key",
        "sec_user_agent",
        mode="after",
    )
    @classmethod
    def _empty_secret_is_none(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None or not value.get_secret_value().strip():
            return None
        return SecretStr(value.get_secret_value().strip())

    @field_validator("massive_api_base", mode="after")
    @classmethod
    def _strip_trailing_slash(cls, value: str) -> str:
        return value.rstrip("/")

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
