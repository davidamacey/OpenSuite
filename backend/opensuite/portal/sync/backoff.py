"""The wait after a failed pass. Implements ``Backoff``.

The arithmetic is Celery's own, so the time a source is closed to beat ticks
(``source.next_attempt_at``) is the countdown of the task's retry.
"""

from __future__ import annotations

from celery.utils.time import get_exponential_backoff_interval

BACKOFF_BASE_S = 60


def backoff_seconds(failures: int, *, cap_s: float) -> float:
    """Base, twice the base, four times it, up to ``cap_s``; nothing without a failure."""
    if failures <= 0:
        return 0
    return get_exponential_backoff_interval(
        factor=BACKOFF_BASE_S, retries=failures - 1, maximum=int(cap_s)
    )
