"""Health check of the scheduler container: ``python -m opensuite.portal.sync.beat_health``.

Every sync interval the scheduler queues the schedule task, and the worker that runs it stamps the
time in Redis. A recent stamp proves the scheduler, the queue and a worker all work. The schedule
file's age cannot: the gdbm file Celery keeps is written in place and its time is not reliably
updated.
"""

from __future__ import annotations

import sys
import time
from typing import cast

from . import tasks
from .celery_app import settings

FLOOR_S = 300
INTERVALS = 3


def is_fresh(stamp: bytes | None, now: float, interval_s: int) -> bool:
    """Whether a stamp is younger than three sync intervals, and never less than five minutes."""
    return stamp is not None and now - float(stamp) < max(INTERVALS * interval_s, FLOOR_S)


def main() -> int:
    stamp = cast(bytes | None, tasks._redis().get(tasks.BEAT_HEARTBEAT))
    return 0 if is_fresh(stamp, time.time(), settings.sync_interval_s) else 1


if __name__ == "__main__":
    sys.exit(main())
