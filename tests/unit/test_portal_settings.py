"""The portal's settings: defaults, lists, bounds and secrets read from files."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy.pool import QueuePool

from opensuite.portal import settings as portal_settings
from opensuite.portal.db.session import create_engine
from opensuite.portal.resources import redis_url
from opensuite.portal.settings import MissingSecretError, PortalSettings


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    for name in list(os.environ):
        if name.startswith("OPENSUITE_"):
            monkeypatch.delenv(name)
    secrets = tmp_path / "run-secrets"
    secrets.mkdir()
    monkeypatch.setattr(portal_settings, "SECRETS_DIR", secrets)
    return secrets


def test_defaults_match_the_plan() -> None:
    settings = PortalSettings()

    assert (settings.db_host, settings.db_port, settings.db_pool_size) == ("postgres", 5432, 10)
    assert settings.require_signin is True
    assert settings.enabled_producers == (
        "opentranscribe",
        "openaudio",
        "openprocessor",
        "ring-detector",
        "openpapers",
    )
    assert settings.sync_max_delete_fraction == 0.2
    assert settings.db_password is None


def test_a_secret_is_read_from_the_file_its_variable_names(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    secret = tmp_path / "pw"
    secret.write_text("s3cret-value\n", encoding="utf-8")
    monkeypatch.setenv("OPENSUITE_DB_PASSWORD_FILE", str(secret))

    settings = PortalSettings()

    assert settings.secret("db_password") == "s3cret-value"
    assert "s3cret-value" not in repr(settings)


def test_a_secret_is_read_from_the_secrets_folder_by_its_name(clean_environment: Path) -> None:
    (clean_environment / "cursor_secret").write_text("from-folder\n", encoding="utf-8")

    assert PortalSettings().secret("cursor_secret") == "from-folder"


def test_a_named_file_that_cannot_be_read_stops_the_start(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("OPENSUITE_DB_PASSWORD_FILE", str(tmp_path / "absent"))

    with pytest.raises(ValueError, match="OPENSUITE_DB_PASSWORD_FILE"):
        PortalSettings()


def test_an_empty_secret_file_stops_the_start(clean_environment: Path) -> None:
    (clean_environment / "db_password").write_text("\n", encoding="utf-8")

    with pytest.raises(ValueError, match="empty"):
        PortalSettings()


def test_asking_for_an_unset_secret_names_where_to_put_it() -> None:
    with pytest.raises(MissingSecretError, match="OPENSUITE_SESSION_SECRET_FILE"):
        PortalSettings().secret("session_secret")


def test_each_library_gets_its_own_key(
    monkeypatch: pytest.MonkeyPatch, clean_environment: Path, tmp_path: Path
) -> None:
    (clean_environment / "op_key_family").write_text("key-one", encoding="utf-8")
    other = tmp_path / "other"
    other.write_text("key-two", encoding="utf-8")
    monkeypatch.setenv("OPENSUITE_OP_KEY_TRIPS_FILE", str(other))
    monkeypatch.setenv("OPENSUITE_OP_LIBRARIES", "family:op_key_family, trips:op_key_trips")

    libraries = PortalSettings().op_libraries

    assert [(lib.slug, lib.key.get_secret_value()) for lib in libraries if lib.key] == [
        ("family", "key-one"),
        ("trips", "key-two"),
    ]


@pytest.mark.parametrize(
    "value",
    ["family", "family:../../etc/passwd", "family:op_key_a,family:op_key_b", "a b:op_key_a"],
)
def test_a_bad_library_list_is_refused(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("OPENSUITE_OP_LIBRARIES", value)

    with pytest.raises(ValidationError, match="op_libraries"):
        PortalSettings()


def test_producers_are_a_comma_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENSUITE_ENABLED_PRODUCERS", "openaudio, opentranscribe")

    assert PortalSettings().enabled_producers == ("openaudio", "opentranscribe")


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ENABLED_PRODUCERS", "openaudio,nothing"),
        ("DB_POOL_SIZE", "0"),
        ("DB_STATEMENT_TIMEOUT_MS", "0"),
        ("SYNC_MAX_DELETE_FRACTION", "1.5"),
        ("OT_URL", "file:///etc/passwd"),
        ("OT_MODE", "guess"),
        ("LLM_REASONING_EFFORT", "none"),
        ("ASK_CONCURRENCY", "0"),
    ],
)
def test_a_value_out_of_bounds_is_refused(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(f"OPENSUITE_{name}", value)

    with pytest.raises(ValidationError, match=name.lower()):
        PortalSettings()


def test_a_validation_error_does_not_repeat_the_input(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENSUITE_REDIS_URL", "redis-password-in-a-bad-url")

    with pytest.raises(ValidationError) as caught:
        PortalSettings()

    assert "redis-password-in-a-bad-url" not in str(caught.value)


async def test_the_pool_is_bounded_and_waits_briefly(clean_environment: Path) -> None:
    (clean_environment / "db_password").write_text("s3cret-value", encoding="utf-8")

    engine = create_engine(PortalSettings())
    pool = engine.pool

    assert isinstance(pool, QueuePool)
    assert (pool.size(), pool._max_overflow, pool.timeout()) == (10, 0, 2.0)
    assert "s3cret-value" not in str(engine.url)
    await engine.dispose()


def test_sessions_use_their_own_redis_database(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENSUITE_REDIS_URL", "redis://:pw@example.org:6380/0")

    assert redis_url(PortalSettings()) == "redis://:pw@example.org:6380/1"


def test_the_engine_keeps_statement_parameters_out_of_logs_and_errors(
    clean_environment: Path,
) -> None:
    # Parameters carry search text and names; SQLAlchemy's hide_parameters keeps them out of
    # INFO logs and StatementError messages (docs.sqlalchemy.org/en/21/core/engines.html).
    (clean_environment / "db_password").write_text("x")
    engine = create_engine(PortalSettings())
    assert engine.sync_engine.hide_parameters is True


@pytest.mark.parametrize(
    ("named", "tz", "zone"),
    [
        (None, None, "UTC"),
        (None, "Europe/Berlin", "Europe/Berlin"),
        (None, ":/etc/localtime", "UTC"),
        ("America/New_York", "Europe/Berlin", "America/New_York"),
    ],
)
def test_the_time_zone_is_named_or_the_systems_or_utc(
    monkeypatch: pytest.MonkeyPatch, named: str | None, tz: str | None, zone: str
) -> None:
    monkeypatch.delenv("TZ", raising=False)
    if tz:
        monkeypatch.setenv("TZ", tz)
    if named:
        monkeypatch.setenv("OPENSUITE_TIMEZONE", named)

    assert PortalSettings().timezone == zone


def test_a_time_zone_nobody_knows_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENSUITE_TIMEZONE", "Mars/Olympus")

    with pytest.raises(ValidationError, match="timezone"):
        PortalSettings()
