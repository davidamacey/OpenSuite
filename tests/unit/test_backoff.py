"""The wait after a failed pass."""

from __future__ import annotations

import pytest

from opensuite.portal.sync.backoff import BACKOFF_BASE_S, backoff_seconds


@pytest.mark.parametrize(("failures", "waits"), [(1, 1), (2, 2), (3, 4), (4, 8)])
def test_the_wait_doubles_with_each_failure(failures: int, waits: int) -> None:
    assert backoff_seconds(failures, cap_s=10_000) == BACKOFF_BASE_S * waits


@pytest.mark.parametrize("failures", [5, 50, 5000])
def test_the_wait_never_passes_the_cap(failures: int) -> None:
    assert backoff_seconds(failures, cap_s=900) == 900


def test_no_failure_means_no_wait() -> None:
    assert backoff_seconds(0, cap_s=900) == 0


def test_a_cap_below_the_base_wins() -> None:
    assert backoff_seconds(1, cap_s=5) == 5
