"""Sizing the vector index and the task that rebuilds it, without a database."""

from __future__ import annotations

from typing import Any

import pytest
from celery.schedules import crontab
from sqlalchemy import make_url
from sqlalchemy.schema import CreateIndex

from opensuite.portal.index import vector_index
from opensuite.portal.index.vector_index import Resize, Sizing, fits, lists_of, probes, wanted_lists
from opensuite.portal.sync import tasks
from opensuite.portal.sync.celery_app import MAINTENANCE_QUEUE, app

SIZING = Sizing(min_rows=100_000, rows_per_list=500, build_threads=2)


@pytest.mark.parametrize(
    ("rows", "lists"),
    [
        (0, 0),
        (99_999, 0),
        (100_000, 200),
        (1_000_000, 2000),
        (2_000_000, 4000),
        (10_000_000, 12_649),  # 4 x sqrt(N)
    ],
)
def test_the_lists_follow_vectorchords_sizing(rows: int, lists: int) -> None:
    assert wanted_lists(rows, SIZING) == lists


@pytest.mark.parametrize(("lists", "wanted"), [(1, 1), (2000, 20), (12_649, 127)])
def test_probes_are_about_one_percent_of_the_lists(lists: int, wanted: int) -> None:
    assert probes(lists) == wanted


@pytest.mark.parametrize(
    ("lists", "wanted", "fit"),
    [
        (0, 0, True),
        (0, 200, False),  # outgrew one list
        (200, 0, False),  # shrank below the threshold
        (2000, 1100, True),
        (2000, 1000, False),
        (1000, 1999, True),
        (1000, 2000, False),
    ],
)
def test_an_index_is_rebuilt_only_when_its_lists_are_twice_off(
    lists: int, wanted: int, fit: bool
) -> None:
    assert fits(lists, wanted) is fit


@pytest.mark.parametrize(
    ("reloptions", "lists"),
    [
        (None, 0),
        (["epsilon=1.4"], 0),
        (["options=\n[build.internal]\nlists = []\n", "epsilon=1.4"], 0),
        (["options=\nresidual_quantization = true\n[build.internal]\nlists = [2000]\n"], 2000),
    ],
)
def test_the_lists_are_read_from_the_index_options(
    reloptions: list[str] | None, lists: int
) -> None:
    assert lists_of(reloptions) == lists


def test_the_new_index_is_built_concurrently_with_its_lists_probes_and_epsilon() -> None:
    index = vector_index._index(vector_index.NEXT, 2000, 3)

    ddl = str(CreateIndex(index).compile(dialect=make_url("postgresql+psycopg://").get_dialect()()))

    assert ddl.startswith(
        "CREATE INDEX CONCURRENTLY ix_item_embedding_embedding_next ON item_embedding "
        "USING vchordrq (embedding vector_cosine_ops)"
    )
    assert "lists = [2000]" in ddl
    assert "build_threads = 3" in ddl
    assert "probes = '20'" in ddl
    assert "epsilon = 1.4" in ddl


def test_the_rebuild_runs_alone_hourly_with_a_time_limit_under_the_visibility_timeout() -> None:
    entries = {entry["task"]: entry for entry in app.conf.beat_schedule.values()}
    task = tasks.size_vector_index

    assert app.amqp.router.route({}, task.name)["queue"].name == MAINTENANCE_QUEUE
    assert entries[task.name]["schedule"] == crontab(minute=15)
    assert (task.soft_time_limit, task.time_limit) == (3240, 3300)
    assert app.conf.broker_transport_options["visibility_timeout"] > 3300


class FakeLock:
    def __init__(self, held: bool) -> None:
        self.held = held

    def locked(self) -> bool:
        return self.held


@pytest.mark.parametrize(("embedding", "runs"), [(True, 0), (False, 1)])
def test_the_rebuild_waits_while_embedding_runs(
    monkeypatch: pytest.MonkeyPatch, embedding: bool, runs: int
) -> None:
    ran: list[Any] = []

    async def resize() -> Resize:
        ran.append(True)
        return Resize("fits", 0, 0, 0)

    monkeypatch.setattr(tasks, "_embed_lock", lambda: FakeLock(embedding))
    monkeypatch.setattr(tasks, "_resize_vector_index", resize)

    tasks.size_vector_index.run()

    assert len(ran) == runs
