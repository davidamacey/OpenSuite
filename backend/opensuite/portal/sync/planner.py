"""Sorts a page of listed assets into new, changed and unchanged. Implements ``SyncPlanner``."""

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
