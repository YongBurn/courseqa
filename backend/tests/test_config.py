import pytest
from pydantic import ValidationError

from courseqa.config import Settings


def test_settings_read_database_url_from_prefixed_environment(monkeypatch):
    monkeypatch.setenv("COURSEQA_DATABASE_URL", "postgresql+asyncpg://qa:qa@localhost:5432/qa")
    assert Settings().database_url == "postgresql+asyncpg://qa:qa@localhost:5432/qa"


def test_settings_default_storage_is_private_relative_path():
    settings = Settings(database_url="postgresql+asyncpg://qa:qa@localhost:5432/qa")
    assert settings.storage_root.as_posix() == "var/private"


def test_production_rejects_local_placeholder_database_url():
    with pytest.raises(ValidationError):
        Settings(environment="production")
