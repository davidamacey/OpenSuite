"""Backups of the shared database server, for real, on a throwaway one (platform_server.py): a dump
comes back with every row, a damaged one changes nothing, and the job keeps and tests its sets."""

from __future__ import annotations

import shutil
import subprocess
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from platform_server import Server, docker, throwaway_server

# Each run of the backup tool is a container of its own, and the schedule test waits for a minute.
pytestmark = [pytest.mark.platform, pytest.mark.timeout(1800)]

APP = "openpapers"
# The check in `guard` raises when the session that loads the rows is a superuser's: a dump holds
# code an app wrote, and a restore must run it as the app.
SCHEMA = """
CREATE FUNCTION public.not_superuser() RETURNS boolean LANGUAGE plpgsql AS $$
BEGIN
    IF (SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname = session_user) THEN
        RAISE EXCEPTION 'an app''s code ran as the superuser';
    END IF;
    RETURN true;
END $$;
CREATE TABLE guard
    (id int PRIMARY KEY, checked boolean DEFAULT true CHECK (public.not_superuser()));
INSERT INTO guard (id) SELECT generate_series(1, 3);
CREATE TABLE doc (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, body text, v vector(3));
INSERT INTO doc (body, v)
    SELECT 'note ' || n, ARRAY[n, 1, 0]::real[]::vector FROM generate_series(1, 500) n;
INSERT INTO doc (body, v) VALUES ('a red bicycle', '[0,0,9]');
CREATE INDEX doc_v ON doc USING vchordrq (v vector_l2_ops);
CREATE INDEX doc_bm25 ON doc USING bm25 (body) WITH (text_config = 'english');
CREATE TABLE "Odd Name" ("Key" int);
INSERT INTO "Odd Name" VALUES (1), (2);
"""
COUNTS = (
    "SELECT (SELECT count(*) FROM guard), (SELECT count(*) FROM doc), "
    '(SELECT count(*) FROM "Odd Name");'
)
ROWS = "3|501|2"


def wait_for(what: Callable[[], bool], seconds: float, label: str) -> None:
    deadline = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < deadline, f"gave up waiting for {label}"
        time.sleep(1)


@pytest.fixture(scope="module")
def backups(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("backups")


@pytest.fixture(scope="module")
def server(tmp_path_factory: pytest.TempPathFactory, backups: Path) -> Iterator[Server]:
    folder = tmp_path_factory.mktemp("platform")
    with throwaway_server(folder, "backup") as server:
        server.ok("provision", APP)
        loaded = server.login(APP, APP, SCHEMA)
        assert loaded.returncode == 0, loaded.stderr
        # From here on the server has a backup folder; `up` starts the job.
        server.env["PLATFORM_BACKUP_DIR"] = str(backups)
        server.env["PLATFORM_BACKUP_KEEP_DAILY"] = "2"
        yield server


def backup_sets(backups: Path, kind: str = "daily") -> list[Path]:
    return sorted(path for path in (backups / kind).glob("2*"))


def status_file(backups: Path, name: str) -> dict[str, str]:
    path = backups / "status" / name
    if not path.exists():
        return {}
    return dict(line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines())


def newest_dump(server: Server, backups: Path) -> Path:
    """A fresh set's dump of the app, copied out so that retention cannot remove it."""
    server.ok("backup")
    copy = backups / "copies" / str(time.monotonic_ns())
    shutil.copytree(backup_sets(backups)[-1], copy)
    return copy / f"{APP}.dump"


def databases(server: Server) -> list[str]:
    return server.admin("SELECT datname FROM pg_database ORDER BY 1;").splitlines()


def counts(server: Server) -> str:
    done = server.login(APP, APP, COUNTS)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def test_without_a_folder_there_is_no_backup_and_check_says_so(server: Server) -> None:
    without = Server(server.project, server.env | {"PLATFORM_BACKUP_DIR": ""}, server.passwords)
    assert "no backups: PLATFORM_BACKUP_DIR is not set" in without.ok("check")
    refused = without.run("backup")
    assert refused.returncode == 1
    assert "PLATFORM_BACKUP_DIR is not set" in refused.stderr


def test_a_folder_that_is_not_there_is_not_made(server: Server, tmp_path: Path) -> None:
    missing = tmp_path / "unmounted"
    env = server.env | {"PLATFORM_BACKUP_DIR": str(missing)}
    refused = Server(server.project, env, server.passwords).run("up")
    assert refused.returncode == 1
    assert "does not exist" in refused.stderr
    assert not missing.exists()


def test_the_job_makes_and_tests_a_first_backup_by_itself(server: Server, backups: Path) -> None:
    server.ok("up")
    wait_for(lambda: status_file(backups, "verify").get("result") == "ok", 180, "the restore test")
    assert status_file(backups, "backup")["result"] == "ok"
    (first,) = backup_sets(backups)
    assert first.stat().st_mode & 0o777 == 0o700
    names = {path.name for path in first.iterdir()}
    assert names == {
        "globals.sql",
        *(f"{APP}.dump{end}" for end in ("", ".info", ".rows", ".sha256")),
    }
    assert all(path.stat().st_mode & 0o777 == 0o600 for path in first.iterdir())
    assert f"CREATE ROLE {APP};" in (first / "globals.sql").read_text(encoding="utf-8")
    rows = (first / f"{APP}.dump.rows").read_text(encoding="utf-8").splitlines()
    assert rows == ['public."Odd Name"|2', "public.doc|501", "public.guard|3"]
    assert len(backup_sets(backups, "weekly")) == 1
    job = f"{server.project}-suite-backup-1"
    health = "{{.State.Health.Status}}"
    wait_for(
        lambda: docker("inspect", "-f", health, job).stdout.strip() == "healthy", 120, "health"
    )
    network = docker("inspect", "-f", "{{.HostConfig.NetworkMode}}", job)
    assert network.stdout.strip() == "none"
    assert "ok    backups:" in server.ok("check")


def test_a_dropped_database_comes_back_with_equal_row_counts(server: Server, backups: Path) -> None:
    dump = newest_dump(server, backups)
    assert counts(server) == ROWS
    server.admin(f"DROP DATABASE {APP} WITH (FORCE);")
    server.ok("restore", APP, str(dump))
    assert counts(server) == ROWS
    found = server.login(
        APP,
        APP,
        "SELECT body FROM doc ORDER BY v <-> '[0,0,9]' LIMIT 1;"
        "SELECT body FROM doc ORDER BY body <@> to_bm25query('bicycle', 'doc_bm25') LIMIT 1;"
        "BEGIN; INSERT INTO doc (body) VALUES ('after') RETURNING id; ROLLBACK;",
    )
    assert found.returncode == 0, found.stderr
    # Both indexes answer, and the id counter came back too.
    lines = [line for line in found.stdout.splitlines() if not line.startswith(("BEGIN", "INSERT"))]
    assert lines == ["a red bicycle", "a red bicycle", "502", "ROLLBACK"]
    owners = "SELECT DISTINCT tableowner FROM pg_tables WHERE schemaname = 'public';"
    assert server.admin(owners, APP) == APP
    assert "FAIL" not in server.ok("check")


def truncated(dump: Path) -> None:
    data = dump.read_bytes()
    dump.write_bytes(data[: len(data) // 2])
    Path(f"{dump}.sha256").unlink()


def one_byte_changed(dump: Path) -> None:
    data = bytearray(dump.read_bytes())
    data[len(data) // 2] ^= 0xFF
    dump.write_bytes(bytes(data))


def rows_missing(dump: Path) -> None:
    rows = Path(f"{dump}.rows")
    rows.write_text(rows.read_text(encoding="utf-8").replace("|501", "|502"), encoding="utf-8")
    Path(f"{dump}.sha256").unlink()


@pytest.mark.parametrize(
    ("damage", "message"),
    [
        (truncated, "end of file"),
        (one_byte_changed, "its checksum does not match"),
        (rows_missing, "do not match"),
    ],
)
def test_a_damaged_dump_leaves_the_live_database_as_it_was(
    server: Server, backups: Path, damage: Callable[[Path], None], message: str
) -> None:
    dump = newest_dump(server, backups)
    oid = f"SELECT oid FROM pg_database WHERE datname = '{APP}';"
    before = (server.admin(oid), databases(server), counts(server))
    damage(dump)
    refused = server.run("restore", APP, str(dump))
    assert refused.returncode != 0
    assert message in refused.stdout + refused.stderr
    assert (server.admin(oid), databases(server), counts(server)) == before


def test_a_restore_over_a_live_database_keeps_the_old_one_closed(
    server: Server, backups: Path
) -> None:
    dump = newest_dump(server, backups)
    server.admin("INSERT INTO doc (body) VALUES ('written after the backup');", APP)
    server.admin(f"ALTER DATABASE {APP} SET search_path = public, pg_temp;")
    server.admin(f"ALTER ROLE {APP} IN DATABASE {APP} SET work_mem = '9MB';")
    out = server.ok("restore", APP, str(dump))
    assert counts(server) == ROWS
    settings = server.login(APP, APP, "SHOW search_path; SHOW work_mem;")
    assert settings.stdout.splitlines() == ["public, pg_temp", "9MB"]
    (old,) = [name for name in databases(server) if name.startswith(f"{APP}_old_")]
    assert f"DROP DATABASE {old};" in out
    closed = f"SELECT datallowconn FROM pg_database WHERE datname = '{old}';"
    assert server.admin(closed) == "f"
    checked = server.ok("check")
    assert "FAIL" not in checked
    assert f"database {old} is kept from a restore" in checked
    server.admin(f"DROP DATABASE {old};")


def test_one_database_is_dumped_on_request(server: Server, tmp_path: Path) -> None:
    server.ok("dump", APP, str(tmp_path))
    (dump,) = tmp_path.glob("*.dump")
    assert dump.name.startswith(f"{APP}-")
    assert dump.stat().st_mode & 0o777 == 0o600
    assert Path(f"{dump}.rows").exists()
    server.ok("restore", APP, str(dump))
    assert counts(server) == ROWS
    for name in databases(server):
        if name.startswith(f"{APP}_old_"):
            server.admin(f"DROP DATABASE {name};")
    refused = server.run("dump", "nobody", str(tmp_path))
    assert refused.returncode == 1
    assert "no database nobody" in refused.stderr
    assert len(list(tmp_path.iterdir())) == 4


def test_only_the_newest_sets_are_kept(server: Server, backups: Path) -> None:
    server.ok("backup")
    first = backup_sets(backups)
    server.ok("backup")
    server.ok("backup")
    kept = backup_sets(backups)
    assert len(kept) == 2
    assert not set(kept) & set(first[:-1])
    # The week keeps its first set, whatever the days drop.
    (week,) = backup_sets(backups, "weekly")
    assert (week / f"{APP}.dump").stat().st_size > 0


def test_the_restore_test_fails_on_a_damaged_set(server: Server, backups: Path) -> None:
    server.ok("backup")
    one_byte_changed(backup_sets(backups)[-1] / f"{APP}.dump")
    failed = server.run("verify")
    assert failed.returncode == 1
    assert f"failed for: {APP}" in failed.stderr
    assert status_file(backups, "verify")["result"] == "failed"
    assert server.run("status").returncode == 1
    checked = server.run("check")
    assert checked.returncode == 1
    assert "FAIL  backups need a look" in checked.stdout
    server.ok("backup")
    server.ok("verify")
    server.ok("status")


def test_a_failed_backup_deletes_nothing_and_shows(server: Server, backups: Path) -> None:
    server.ok("backup")
    server.ok("backup")
    before = backup_sets(backups)
    # A name the job does not take: psql would read it as a connection string.
    server.admin('CREATE DATABASE "host=elsewhere";')
    try:
        failed = server.run("backup")
        assert failed.returncode == 1
        assert "failed for: host=elsewhere" in failed.stderr
    finally:
        server.admin('DROP DATABASE "host=elsewhere";')
    after = backup_sets(backups)
    assert set(before) < set(after)
    assert (after[-1] / f"{APP}.dump").exists()
    assert status_file(backups, "backup")["result"] == "failed"
    assert server.run("status").returncode == 1
    server.ok("backup")
    assert len(backup_sets(backups)) == 2
    server.ok("status")


# A closer match than the built-in `format` for the catalog's `name` columns, so a superuser's
# session with `public` on its search path would run it.
LOOKALIKE = """
CREATE FUNCTION public.format(text, name, name) RETURNS text LANGUAGE plpgsql AS $$
BEGIN
    IF (SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname = current_user) THEN
        RAISE EXCEPTION 'an app''s function ran as the superuser';
    END IF;
    RETURN pg_catalog.format($1, $2, $3);
END $$;
"""


def test_an_apps_lookalike_function_never_runs_as_the_superuser(server: Server) -> None:
    planted = server.login(APP, APP, LOOKALIKE)
    assert planted.returncode == 0, planted.stderr
    try:
        server.ok("backup")
        server.ok("verify")
    finally:
        server.admin("DROP FUNCTION public.format(text, name, name);", APP)


def test_the_job_backs_up_at_its_hour_and_survives_a_server_restart(
    server: Server, backups: Path
) -> None:
    restarted = docker("restart", server.container)
    assert restarted.returncode == 0, restarted.stderr
    # Far enough ahead for the job to start first.
    at = datetime.now(UTC) + timedelta(seconds=90)
    server.env["PLATFORM_BACKUP_TIME"] = at.strftime("%H:%M")
    before = backup_sets(backups)[-1]
    server.ok("up")
    job = f"{server.project}-suite-backup-1"

    def logged() -> str:
        done = subprocess.run(
            ["docker", "logs", job], capture_output=True, text=True, timeout=60, check=False
        )
        return done.stdout + done.stderr

    wait_for(lambda: "next backup at" in logged(), 60, "the schedule")
    assert backup_sets(backups)[-1] == before
    wait_for(lambda: backup_sets(backups)[-1] != before, 150, "the scheduled backup")
    wait_for(lambda: status_file(backups, "backup").get("result") == "ok", 60, "its status")
    assert logged().count("next backup at") >= 1
