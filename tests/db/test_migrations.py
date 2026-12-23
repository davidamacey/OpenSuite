"""The revisions on a real PostgreSQL with VectorChord (the db tier).

``MIGRATION_TEST_URL`` is a ``postgresql+psycopg://`` URL of a server whose role may create
databases and extensions. Each test gets a database of its own, so every upgrade starts empty.
The structure follows the claude-setup migration template.
"""

from __future__ import annotations

import ast
import os
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import NullPool

from opensuite.portal.db.models import Base

pytestmark = pytest.mark.db

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "backend" / "alembic.ini"
ALLOWED_IMPORT_ROOTS = {"alembic", "sqlalchemy", *sys.stdlib_module_names}
NAMED_OPS = {
    "create_check_constraint",
    "create_unique_constraint",
    "create_foreign_key",
    "create_primary_key",
    "create_index",
}
NAMED_SA = {
    "CheckConstraint",
    "UniqueConstraint",
    "ForeignKeyConstraint",
    "PrimaryKeyConstraint",
    "Index",
}


def scripts() -> ScriptDirectory:
    return ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))


def revision_files() -> list[Path]:
    return sorted(Path(scripts().versions).glob("[0-9]*.py"))


@pytest.fixture
def database() -> Iterator[str]:
    """An empty database, dropped afterwards."""
    server = make_url(os.environ["MIGRATION_TEST_URL"])
    name = f"migration_{uuid.uuid4().hex}"
    admin = create_engine(server, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        yield server.set(database=name).render_as_string(hide_password=False)
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture
def config(database: str) -> Config:
    made = Config(str(ALEMBIC_INI))
    made.set_main_option("sqlalchemy.url", database.replace("%", "%%"))
    return made


def test_an_empty_database_upgrades_to_head_with_the_producers(
    config: Config, database: str
) -> None:
    command.upgrade(config, "head")

    engine = create_engine(database, poolclass=NullPool)
    with engine.connect() as connection:
        keys = connection.execute(text("SELECT key FROM producer ORDER BY id")).scalars().all()
    assert keys == ["opentranscribe", "openaudio", "openprocessor", "ring-detector", "openpapers"]


@pytest.mark.parametrize(
    ("region", "allowed"),
    [
        ("NULL", True),
        ("'{0,0.5,1,1}'", True),
        ("'{}'", False),
        ("'{0,0,1}'", False),
        ("'{0,0,1.5,1}'", False),
        ("'{0,NULL,1,1}'", False),
        ("'{{0,0},{1,1}}'", False),
    ],
)
def test_a_region_is_four_numbers_of_the_page(
    config: Config, database: str, region: str, allowed: bool
) -> None:
    command.upgrade(config, "head")

    engine = create_engine(database, poolclass=NullPool)
    insert = text(
        "WITH s AS (INSERT INTO source (producer_id, account) "
        "SELECT id, 'house' FROM producer WHERE key = 'openpapers' RETURNING id), "
        "a AS (INSERT INTO asset (source_id, external_id, kind, fingerprint) "
        "SELECT id, 'd', 'document', '1' FROM s RETURNING id), "
        "t AS (INSERT INTO track (asset_id, kind, fingerprint) "
        "SELECT id, 'text', 'f' FROM a RETURNING id, asset_id) "
        "INSERT INTO item (track_id, asset_id, kind, page, region) "
        f"SELECT id, asset_id, 'text', 1, CAST({region} AS real[]) FROM t"
    )
    with engine.connect() as connection:
        if allowed:
            assert connection.execute(insert).rowcount == 1
        else:
            with pytest.raises(IntegrityError, match="ck_item_region"):
                connection.execute(insert)


def test_downgrade_to_base_then_upgrade_again(config: Config, database: str) -> None:
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    command.upgrade(config, "head")

    engine = create_engine(database, poolclass=NullPool)
    with engine.connect() as connection:
        version = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    assert version == scripts().get_current_head()


def test_the_vector_index_keeps_its_search_width(config: Config, database: str) -> None:
    command.upgrade(config, "head")

    engine = create_engine(database, poolclass=NullPool)
    with engine.connect() as connection:
        options = connection.execute(
            text("SELECT reloptions FROM pg_class WHERE relname = 'ix_item_embedding_embedding'")
        ).scalar_one()
    assert options == ["epsilon=1.4"]


def test_there_is_exactly_one_head() -> None:
    heads = scripts().get_heads()

    assert len(heads) == 1, f"merge or rebase the revisions: heads are {heads}"


def test_the_models_match_the_migrations(config: Config, database: str) -> None:
    command.upgrade(config, "head")

    engine = create_engine(database, poolclass=NullPool)
    with engine.connect() as connection:
        drift = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    assert drift == []


def test_revisions_import_no_application_code() -> None:
    offenders = []
    for path in revision_files():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            roots = []
            if isinstance(node, ast.Import):
                roots = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                roots = [(node.module or ".").split(".")[0] if node.level == 0 else "."]
            offenders += [
                f"{path.name}: imports {r}" for r in roots if r not in ALLOWED_IMPORT_ROOTS
            ]

    assert revision_files()
    assert not offenders, offenders


def test_explicit_names_use_op_f() -> None:
    offenders = []
    for path in revision_files():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.Call):
                continue
            attr = node.func.attr if isinstance(node.func, ast.Attribute) else ""
            names = node.args[:1] if attr in NAMED_OPS else []
            if attr in NAMED_SA:
                names = [kw.value for kw in node.keywords if kw.arg == "name"]
            offenders += [
                f"{path.name}:{node.lineno}: {attr} has a bare name; wrap it in op.f()"
                for value in names
                if isinstance(value, (ast.Constant, ast.JoinedStr))
            ]

    assert not offenders, offenders
