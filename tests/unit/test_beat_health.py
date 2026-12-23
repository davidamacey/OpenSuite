"""Scheduler health: the schedule task it queues stamps Redis; the stamp must be recent."""

from __future__ import annotations

import pytest

from conftest import FakeRedis
from opensuite.portal.settings import PortalSettings
from opensuite.portal.sync import beat_health, tasks


@pytest.fixture
def redis(fake_redis: FakeRedis, monkeypatch: pytest.MonkeyPatch) -> FakeRedis:
    monkeypatch.setattr(tasks, "settings", PortalSettings(enabled_producers=()))
    return fake_redis


def test_each_scheduled_pass_stamps_the_heartbeat(redis: FakeRedis) -> None:
    tasks.schedule_sync()
    assert redis.get(tasks.BEAT_HEARTBEAT) is not None


@pytest.mark.parametrize(("age_s", "fresh"), [(10, True), (359, True), (361, False)])
def test_a_stamp_is_fresh_for_three_sync_intervals(age_s: int, fresh: bool) -> None:
    assert beat_health.is_fresh(str(1000 - age_s).encode(), now=1000, interval_s=120) is fresh


def test_the_floor_is_five_minutes_for_short_intervals() -> None:
    assert beat_health.is_fresh(b"710", now=1000, interval_s=10)
    assert not beat_health.is_fresh(b"690", now=1000, interval_s=10)


def test_no_stamp_is_not_fresh() -> None:
    assert not beat_health.is_fresh(None, now=1000, interval_s=120)


def test_the_check_exits_nonzero_without_a_stamp(redis: FakeRedis) -> None:
    assert beat_health.main() == 1
    tasks.schedule_sync()
    assert beat_health.main() == 0
