"""The shared database server, for real: a throwaway compose project with its own name, networks,
volume and password folder, removed at the end. Holds the isolation test of the shared platform."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "platform" / "suite-db.sh"
IMAGE = "opensuite-postgres:18"

# The first run builds the image.
pytestmark = [pytest.mark.platform, pytest.mark.timeout(1800)]

SMALL = {
    "PLATFORM_MEMORY_LIMIT": "2g",
    "PLATFORM_SHARED_BUFFERS": "256MB",
    "PLATFORM_EFFECTIVE_CACHE_SIZE": "768MB",
    "PLATFORM_MAINTENANCE_WORK_MEM": "128MB",
    "PLATFORM_MAX_CONNECTIONS": "200",
    "PLATFORM_SHM_SIZE": "256m",
    "PLATFORM_CPUS": "2",
}


def docker(*args: str, stdin: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", *args], input=stdin, capture_output=True, text=True, timeout=600, check=False
    )


@dataclass(frozen=True)
class Server:
    project: str
    env: dict[str, str]
    passwords: Path

    @property
    def container(self) -> str:
        return f"{self.project}-suite-postgres-1"

    @property
    def client(self) -> str:
        return f"{self.project}-client"

    def run(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(SCRIPT), *args],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=1500,
            check=False,
        )

    def ok(self, *args: str) -> str:
        done = self.run(*args)
        assert done.returncode == 0, done.stdout + done.stderr
        return done.stdout

    def admin(self, statement: str, database: str = "postgres") -> str:
        done = docker(
            "exec", self.container, "psql", "-X", "-At", "-v", "ON_ERROR_STOP=1",
            "-U", "postgres", "-d", database, "-c", statement,
        )  # fmt: skip
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    def password(self, role: str) -> str:
        return (self.passwords / f"{role}_db_password").read_text(encoding="utf-8").strip()

    def session(self, role: str, database: str) -> list[str]:
        """A psql in a second container: it reaches the server over the network, as an app does.
        Its standard input is the password line, then SQL."""
        return [
            "docker", "exec", "-i", self.client, "sh", "-c",
            'IFS= read -r PGPASSWORD; export PGPASSWORD; '
            'exec psql -X -At -w -v ON_ERROR_STOP=1 -h suite-postgres -U "$1" -d "$2" -f -',
            "sh", role, database,
        ]  # fmt: skip

    def login(
        self, role: str, database: str, sql: str = "SELECT 1;", password: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        secret = self.password(role) if password is None else password
        return subprocess.run(
            self.session(role, database),
            input=f"{secret}\n{sql}\n",
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )


@pytest.fixture(scope="module")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Server]:
    project = f"suitedbtest{os.getpid()}"
    folder = tmp_path_factory.mktemp("platform")
    env = (
        dict(os.environ)
        | SMALL
        | {
            "COMPOSE_PROJECT_NAME": project,
            "PLATFORM_SECRETS_DIR": str(folder / "pw"),
            "SUITE_DB_NETWORK": f"{project}-db",
            "SUITE_API_NETWORK": f"{project}-api",
        }
    )
    server = Server(project, env, folder / "pw")
    limited = folder / "limited.needs"
    limited.write_text("postgres=18\nconnections=3\n", encoding="utf-8")
    try:
        server.ok("up")
        started = docker(
            "run", "-d", "--name", server.client, "--network", f"{project}-db",
            "--user", "postgres", "--entrypoint", "sleep", IMAGE, "3600",
        )  # fmt: skip
        assert started.returncode == 0, started.stderr
        for app in ("openpapers", "opensoundroom", "opensuite"):
            server.ok("provision", app)
        server.ok("provision", "limited", "--needs", str(limited))
        yield server
    finally:
        docker("rm", "-f", "-v", server.client)
        subprocess.run(
            ["docker", "compose", "--project-directory", str(ROOT / "platform"),
             "-f", str(ROOT / "platform" / "compose.yaml"), "down", "-v", "--remove-orphans"],
            env=env, capture_output=True, timeout=600, check=False,
        )  # fmt: skip
        docker("network", "rm", f"{project}-db", f"{project}-api")


@pytest.mark.parametrize(
    ("role", "other"), [("openpapers", "opensoundroom"), ("opensoundroom", "openpapers")]
)
def test_an_app_password_opens_only_its_own_database(server: Server, role: str, other: str) -> None:
    own = server.login(role, role)
    assert own.returncode == 0, own.stderr
    for database in (other, "postgres", "template1"):
        refused = server.login(role, database)
        assert refused.returncode != 0
        assert "permission denied for database" in refused.stderr
    wrong = server.login(role, role, password="not-the-password")
    assert "password authentication failed" in wrong.stderr


@pytest.mark.parametrize(
    "statement",
    [
        "CREATE DATABASE grab;",
        "CREATE ROLE grab;",
        "CREATE EXTENSION dblink;",
        "CREATE EXTENSION postgres_fdw;",
        "SET ROLE postgres;",
        "ALTER ROLE openpapers SUPERUSER;",
        "ALTER ROLE openpapers CONNECTION LIMIT -1;",
        "COPY (SELECT 1) TO PROGRAM 'id';",
    ],
)
def test_an_app_role_has_no_server_wide_right(server: Server, statement: str) -> None:
    refused = server.login("openpapers", "openpapers", statement)
    assert refused.returncode != 0
    assert "permission denied" in refused.stderr


def test_an_app_creates_and_searches_its_indexes_as_its_own_role(server: Server) -> None:
    done = server.login(
        "openpapers",
        "openpapers",
        """
        CREATE EXTENSION IF NOT EXISTS vchord CASCADE;
        CREATE EXTENSION IF NOT EXISTS pg_textsearch;
        CREATE TABLE doc
            (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, body text, v vector(3));
        CREATE INDEX doc_v ON doc USING vchordrq (v vector_l2_ops);
        CREATE INDEX doc_bm25 ON doc USING bm25 (body) WITH (text_config = 'english');
        INSERT INTO doc (body, v) VALUES ('a red bicycle', '[1,0,0]'), ('a blue boat', '[0,1,0]');
        SELECT body FROM doc ORDER BY v <-> '[0,1,0]' LIMIT 1;
        SELECT body FROM doc ORDER BY body <@> to_bm25query('bicycle', 'doc_bm25') LIMIT 1;
        """,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[-2:] == ["a blue boat", "a red bicycle"]


def test_this_apps_migrations_run_as_its_own_role(server: Server) -> None:
    # The network is internal and no port is published; this host still reaches the bridge address.
    address = docker(
        "inspect",
        "-f",
        "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}",
        server.container,
    ).stdout.strip()
    env = dict(os.environ) | {
        "OPENSUITE_DB_HOST": address,
        "OPENSUITE_DB_PORT": "5432",
        "OPENSUITE_DB_NAME": "opensuite",
        "OPENSUITE_DB_USER": "opensuite",
        "OPENSUITE_DB_PASSWORD": server.password("opensuite"),
    }
    done = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "backend/alembic.ini", "upgrade", "head"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=300, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr
    revision = server.login("opensuite", "opensuite", "SELECT version_num FROM alembic_version;")
    assert revision.stdout.strip().startswith("00")


def test_the_connection_limit_stops_only_that_app(server: Server) -> None:
    held = []
    try:
        for _ in range(3):
            process = subprocess.Popen(
                server.session("limited", "limited"),
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                text=True,
            )
            assert process.stdin is not None
            process.stdin.write(f"{server.password('limited')}\nSELECT pg_sleep(120);\n")
            process.stdin.close()
            held.append(process)
        count = "SELECT count(*) FROM pg_stat_activity WHERE usename = 'limited';"
        deadline = time.monotonic() + 30
        while server.admin(count) != "3" and time.monotonic() < deadline:
            time.sleep(0.2)
        assert server.admin(count) == "3"
        fourth = server.login("limited", "limited")
        assert "too many connections for role" in fourth.stderr
        assert server.login("openpapers", "openpapers").returncode == 0
    finally:
        server.admin(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE usename = 'limited';"
        )
        for process in held:
            process.wait(timeout=60)


def snapshot(server: Server) -> tuple[str, ...]:
    """Everything `provision` writes: roles with their password hashes, databases with their
    rights, installed extensions and the password file."""
    file = server.passwords / "openpapers_db_password"
    return (
        server.admin(
            "SELECT rolname, rolsuper, rolcreatedb, rolcreaterole, rolcanlogin, rolconnlimit, "
            "rolpassword FROM pg_authid WHERE rolname !~ '^pg_' ORDER BY 1;"
        ),
        server.admin("SELECT oid, datname, datdba, datacl FROM pg_database ORDER BY 1;"),
        server.admin("SELECT oid, extname, extversion FROM pg_extension ORDER BY 1;", "openpapers"),
        file.read_text(encoding="utf-8"),
        str(file.stat().st_mtime_ns),
        oct(file.stat().st_mode & 0o777),
    )


def test_provision_and_up_again_change_nothing(server: Server) -> None:
    before = snapshot(server)
    superuser = (server.passwords / "superuser_password").read_text(encoding="utf-8")
    server.ok("up")
    server.ok("provision", "openpapers")
    assert snapshot(server) == before
    assert before[-1] == "0o600"
    assert (server.passwords / "superuser_password").read_text(encoding="utf-8") == superuser


def test_no_password_is_printed_or_logged(server: Server) -> None:
    out = server.ok("provision", "openpapers") + server.ok("check")
    logs = docker("logs", server.container)
    for role in ("openpapers", "opensoundroom"):
        assert server.password(role) not in out + logs.stdout + logs.stderr


def test_provision_does_not_take_over_what_is_there(server: Server, tmp_path: Path) -> None:
    needs = tmp_path / "taken.needs"
    needs.write_text("connections=5\n", encoding="utf-8")
    server.admin("CREATE DATABASE taken;")
    try:
        refused = server.run("provision", "taken", "--needs", str(needs))
        assert refused.returncode == 1
        assert "belongs to postgres" in refused.stderr
        assert server.admin("SELECT count(*) FROM pg_roles WHERE rolname = 'taken';") == "0"
    finally:
        server.admin("DROP DATABASE taken;")


def test_a_lost_password_file_is_replaced_only_on_request(server: Server, tmp_path: Path) -> None:
    needs = tmp_path / "lost.needs"
    needs.write_text("connections=5\n", encoding="utf-8")
    server.ok("provision", "lost", "--needs", str(needs))
    old = server.password("lost")
    (server.passwords / "lost_db_password").unlink()
    refused = server.run("provision", "lost", "--needs", str(needs))
    assert refused.returncode == 1
    assert "--reset-password" in refused.stderr
    server.ok("provision", "lost", "--needs", str(needs), "--reset-password")
    assert server.password("lost") != old
    assert server.login("lost", "lost").returncode == 0
    assert server.login("lost", "lost", password=old).returncode != 0


def test_a_new_database_can_keep_the_locale_of_the_old_one(server: Server, tmp_path: Path) -> None:
    needs = tmp_path / "moved.needs"
    needs.write_text("connections=5\n", encoding="utf-8")
    server.ok("provision", "moved", "--needs", str(needs), "--locale", "C")
    query = "SELECT datcollate FROM pg_database WHERE datname = 'moved';"
    assert server.admin(query) == "C"


def test_check_fails_on_a_breach_and_passes_without_it(server: Server) -> None:
    assert "FAIL" not in server.ok("check")
    server.admin("GRANT CONNECT ON DATABASE opensoundroom TO openpapers;")
    try:
        breached = server.run("check")
        assert breached.returncode == 1
        assert "role openpapers may connect to database opensoundroom" in breached.stdout
        assert "password of openpapers opens database opensoundroom" in breached.stdout
    finally:
        server.admin("REVOKE CONNECT ON DATABASE opensoundroom FROM openpapers;")
    assert "FAIL" not in server.ok("check")


def test_no_port_is_published_and_the_database_network_is_internal(server: Server) -> None:
    ports = docker("port", server.container)
    assert ports.returncode == 0
    assert ports.stdout.strip() == ""
    network = docker("network", "inspect", "-f", "{{.Internal}}", f"{server.project}-db")
    assert network.stdout.strip() == "true"
