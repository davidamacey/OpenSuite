"""The Celery application: broker, queues, time limits and the beat schedule.

``celery -A opensuite.portal.sync.celery_app worker -Q sync,embed``, ``... worker -Q maintenance
--concurrency 1`` and ``... beat``. Nothing connects on import. No results are stored: the index
records what each pass did.
"""

from __future__ import annotations

import logging
import os

from celery import Celery
from celery.schedules import crontab
from celery.signals import worker_process_init

from ..settings import PortalSettings
from . import EMBED_QUEUE, SYNC_QUEUE

TIME_LIMIT_S = 1800
SOFT_TIME_LIMIT_S = 1740
VISIBILITY_TIMEOUT_S = 3600  # longer than any task or retry countdown, or Redis sends it twice
EMBED_EVERY_S = 30
NICE_INCREMENT = 10
MAINTENANCE_QUEUE = "maintenance"
# A vector index rebuild: about 5 minutes at 1 M vectors on 4 threads. Under the visibility timeout.
VECTOR_INDEX_TIME_LIMIT_S = 3300
VECTOR_INDEX_SOFT_TIME_LIMIT_S = 3240

SCHEDULE_TASK = "opensuite.sync.schedule"
SOURCE_TASK = "opensuite.sync.source"
PRUNE_TASK = "opensuite.sync.prune_runs"
EMBED_TASK = "opensuite.embed.pending"
VECTOR_INDEX_TASK = "opensuite.maintenance.vector_index"

settings = PortalSettings()
logging.getLogger("opensuite").setLevel(settings.log_level)
app = Celery(
    "opensuite",
    broker=str(settings.redis_url),
    include=["opensuite.portal.sync.tasks"],
)
app.conf.update(
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_time_limit=TIME_LIMIT_S,
    task_soft_time_limit=SOFT_TIME_LIMIT_S,
    task_ignore_result=True,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": VISIBILITY_TIMEOUT_S},
    task_routes={
        SCHEDULE_TASK: {"queue": SYNC_QUEUE},
        SOURCE_TASK: {"queue": SYNC_QUEUE},
        PRUNE_TASK: {"queue": SYNC_QUEUE},
        EMBED_TASK: {"queue": EMBED_QUEUE},
        VECTOR_INDEX_TASK: {"queue": MAINTENANCE_QUEUE},
    },
    # A tick that no worker took before the next one is dropped, so none pile up.
    beat_schedule={
        "sync": {
            "task": SCHEDULE_TASK,
            "schedule": settings.sync_interval_s,
            "options": {"expires": settings.sync_interval_s},
        },
        "embed": {
            "task": EMBED_TASK,
            "schedule": EMBED_EVERY_S,
            "options": {"expires": EMBED_EVERY_S},
        },
        # A clock time, not an interval: beat's schedule file does not outlive its container.
        "prune-runs": {"task": PRUNE_TASK, "schedule": crontab(hour=3, minute=30)},
        "vector-index": {
            "task": VECTOR_INDEX_TASK,
            "schedule": crontab(minute=15),
            "options": {"expires": 3000},
        },
    },
)


@worker_process_init.connect
def _lower_priority(**_: object) -> None:
    """Synchronisation and embedding give way to everything else on the host."""
    os.nice(NICE_INCREMENT)
