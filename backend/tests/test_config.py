"""M1 config tests."""
import pytest

from app.config import Settings, get_settings


def test_live_mode_raises() -> None:
    with pytest.raises(Exception):
        Settings(paypal_mode="live")


def test_agents_enabled_parsed_from_csv() -> None:
    s = Settings(agents_enabled="collector,sentinel")
    assert s.agents_enabled == ["collector", "sentinel"]


def test_get_settings_cached() -> None:
    assert get_settings() is get_settings()


def test_database_url_remote_requires_tls() -> None:
    s = Settings(database_url="postgres://u:p@ep-x-pooler.ap-southeast-1.aws.neon.tech/neondb")
    assert s.database_url.startswith("postgresql://")
    assert "sslmode=require" in s.database_url


def test_database_url_keeps_existing_sslmode() -> None:
    s = Settings(database_url="postgresql://u:p@neon.example/db?sslmode=verify-full")
    assert "sslmode=verify-full" in s.database_url


def test_database_url_local_untouched() -> None:
    assert Settings(database_url="postgresql://aegis:aegis@localhost:5432/aegis").database_url == \
        "postgresql://aegis:aegis@localhost:5432/aegis"


def test_pooler_disables_prepared_statements() -> None:
    from app.db import _conninfo

    _, kwargs = _conninfo("postgresql://u:p@ep-x-pooler.ap-southeast-1.aws.neon.tech/neondb")
    assert kwargs["prepare_threshold"] is None

    _, direct = _conninfo("postgresql://u:p@ep-x.ap-southeast-1.aws.neon.tech/neondb")
    assert "prepare_threshold" not in direct