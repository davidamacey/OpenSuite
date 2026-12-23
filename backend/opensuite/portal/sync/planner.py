"""The pass's decisions, without I/O.

:func:`plan_page` sorts listed assets into new, changed and unchanged (``SyncPlanner``);
:func:`trips_delete_guard` says when deleting the unlisted ones is held back.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ..producers.models import AssetRef
from . import SyncPlan


def plan_page(refs: Sequence[AssetRef], stored: Mapping[str, str]) -> SyncPlan:
    """``stored`` maps external id to fingerprint.

    A cursor-paged listing can repeat an asset when others arrive meanwhile; it is planned once.
    """
    unique = {ref.external_id: ref for ref in refs}.values()
    new: list[AssetRef] = []
    changed: list[AssetRef] = []
    unchanged: list[AssetRef] = []
    for ref in unique:
        known = stored.get(ref.external_id)
        if known is None:
            new.append(ref)
        elif known != ref.fingerprint:
            changed.append(ref)
        else:
            unchanged.append(ref)
    return SyncPlan(tuple(new), tuple(changed), tuple(unchanged))


def trips_delete_guard(doomed: int, total: int, *, max_fraction: float, floor: int) -> bool:
    """Both limits must be passed: a few deletions are normal in a small source."""
    return doomed > floor and doomed > max_fraction * total
