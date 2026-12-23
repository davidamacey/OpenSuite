"""Synchronisation: Celery beat and worker pull from the producers into the index.

The Celery application is ``opensuite.portal.sync.celery_app``; its queues are below. ``planner``
implements :class:`SyncPlanner` and ``backoff`` implements :class:`Backoff`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from ..producers.models import AssetRef

SYNC_QUEUE = "sync"
EMBED_QUEUE = "embed"


@dataclass(frozen=True)
class SyncPlan:
    """A page of an enumeration, sorted by what must happen to each asset."""

    new: tuple[AssetRef, ...] = ()
    changed: tuple[AssetRef, ...] = ()
    unchanged: tuple[AssetRef, ...] = ()


class SyncPlanner(Protocol):
    """Compare listed assets with the stored fingerprints. No I/O."""

    def __call__(self, refs: Sequence[AssetRef], stored: Mapping[str, str]) -> SyncPlan:
        """``stored`` maps external id to fingerprint."""
        ...


class Backoff(Protocol):
    """The wait after a failed pass. No I/O."""

    def __call__(self, failures: int, *, cap_s: float) -> float:
        """Seconds: grows exponentially with ``failures`` up to ``cap_s``."""
        ...
