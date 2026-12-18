from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from noam.settings import ENV_FILE, REPO_ROOT, Settings

ENV_VARS = (
    "DATA_ROOT",
    "DB_URL",
    "LOG_LEVEL",
    "DATA_START_DATE",
    "MASSIVE_API_KEY",
    "MASSIVE_S3_ACCESS_KEY",
    "MASSIVE_S3_SECRET_KEY",
    "MASSIVE_S3_ENDPOINT",
    "MASSIVE_S3_BUCKET",
    "MASSIVE_API_BASE",
    "SEC_USER_AGENT",
    "NOAM_WORKERS",
    "NOAM_CORS_ORIGINS",
)


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)


def load(env_file: Path | None = None) -> Settings:
    """Load settings from the environment (and `env_file`), never from the developer's `.env`."""
    return Settings(_env_file=env_file)  # pyright: ignore[reportCallIssue]


def test_env_file_is_at_repository_root() -> None:
    assert ENV_FILE.parent == REPO_ROOT
    assert (REPO_ROOT / "CLAUDE.md").is_file()


def test_data_root_is_required() -> None:
    with pytest.raises(ValidationError, match="data_root"):
        load()


def test_data_root_must_be_absolute(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATA_ROOT", "relative/data")
    with pytest.raises(ValidationError, match="absolute"):
        load()


def test_reads_environment_and_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))
    settings = load()
    assert settings.data_root == tmp_path
    assert settings.log_level == "INFO"
    assert settings.db_url == f"sqlite:///{(tmp_path / 'db' / 'noam.sqlite').as_posix()}"


def test_explicit_values_override_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("DB_URL", "sqlite:///:memory:")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    settings = load()
    assert settings.db_url == "sqlite:///:memory:"
    assert settings.log_level == "DEBUG"


def test_invalid_log_level_is_rejected(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("LOG_LEVEL", "VERBOSE")
    with pytest.raises(ValidationError, match="log_level"):
        load()


def test_reads_dotenv_file(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    env_file = tmp_path / ".env"
    env_file.write_text(f"DATA_ROOT={data_root}\nLOG_LEVEL=WARNING\n", encoding="utf-8")
    settings = load(env_file)
    assert settings.data_root == data_root
    assert settings.log_level == "WARNING"


def test_loading_performs_no_io_on_data_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    data_root = tmp_path / "does_not_exist"
    monkeypatch.setenv("DATA_ROOT", str(data_root))
    load()
    assert not data_root.exists()


def test_ingestion_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))
    settings = load()
    assert settings.data_start_date == date(2017, 1, 1)
    assert settings.massive_api_key is None
    assert settings.massive_s3_access_key is None
    assert settings.sec_user_agent is None
    assert settings.massive_s3_endpoint == "https://files.massive.com"
    assert settings.massive_s3_bucket == "flatfiles"
    assert settings.massive_api_base == "https://api.massive.com"


def test_secrets_are_never_rendered(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("MASSIVE_API_KEY", "api-sentinel-123")
    monkeypatch.setenv("MASSIVE_S3_ACCESS_KEY", "s3-access-sentinel")
    monkeypatch.setenv("MASSIVE_S3_SECRET_KEY", "s3-secret-sentinel")
    monkeypatch.setenv("SEC_USER_AGENT", "Jane Doe jane@example.org")
    monkeypatch.setenv("MASSIVE_API_BASE", "https://api.example.org/")
    settings = load()
    rendered = repr(settings) + str(settings) + settings.model_dump_json()
    for sentinel in ("api-sentinel-123", "s3-access-sentinel", "s3-secret-sentinel", "jane@"):
        assert sentinel not in rendered
    assert settings.massive_api_key is not None
    assert settings.massive_api_key.get_secret_value() == "api-sentinel-123"
    assert settings.massive_api_base == "https://api.example.org"


def test_blank_secret_is_none(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("MASSIVE_API_KEY", "   ")
    assert load().massive_api_key is None


def test_machine_settings_of_the_vps(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """NOAM_WORKERS and NOAM_CORS_ORIGINS (DEPLOIEMENT_VPS, DEP-06)."""
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))
    monkeypatch.setenv("NOAM_WORKERS", "5")
    monkeypatch.setenv("NOAM_CORS_ORIGINS", " http://noam-vps:8081/ ,, http://x:1")
    s = load()
    assert s.noam_workers == 5
    assert s.cors_origins == ("http://noam-vps:8081", "http://x:1")
    monkeypatch.delenv("NOAM_WORKERS")
    monkeypatch.delenv("NOAM_CORS_ORIGINS")
    s = load()
    assert s.noam_workers is None and s.cors_origins == ()
