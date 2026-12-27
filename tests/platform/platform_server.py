"""A throwaway shared database server: its own compose project, networks, volumes and password
folder, all removed at the end."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "platform" / "suite-db.sh"
IMAGE = "opensuite-postgres:18"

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


@contextmanager
def throwaway_server(folder: Path, name: str, **settings: str) -> Iterator[Server]:
    """Starts a server named after `name` and this process, with `folder/pw` for its passwords."""
    project = f"suitedbtest{name}{os.getpid()}"
    env = (
        dict(os.environ)
        | SMALL
        | {
            "COMPOSE_PROJECT_NAME": project,
            "PLATFORM_SECRETS_DIR": str(folder / "pw"),
            "SUITE_DB_NETWORK": f"{project}-db",
            "SUITE_API_NETWORK": f"{project}-api",
            # Set in the environment, so that a platform/.env of the checkout cannot point here.
            "PLATFORM_BACKUP_DIR": "",
        }
        | settings
    )
    server = Server(project, env, folder / "pw")
    try:
        server.ok("up")
        started = docker(
            "run", "-d", "--name", server.client, "--network", f"{project}-db",
            "--user", "postgres", "--entrypoint", "sleep", IMAGE, "3600",
        )  # fmt: skip
        assert started.returncode == 0, started.stderr
        yield server
    finally:
        docker("rm", "-f", "-v", server.client)
        subprocess.run(
            ["docker", "compose", "--project-directory", str(ROOT / "platform"),
             "-f", str(ROOT / "platform" / "compose.yaml"), "--profile", "backup",
             "down", "-v", "--remove-orphans"],
            env=env, capture_output=True, timeout=600, check=False,
        )  # fmt: skip
        docker("network", "rm", f"{project}-db", f"{project}-api")
