"""Join the registry with the last probe results into what the page shows."""

from __future__ import annotations

from .links import app_url
from .prober import Prober, Status
from .registry import AppEntry, Registry
from .schemas import AppOut, AppsOut, GroupOut

STATUS_LABELS: dict[Status, str] = {
    Status.UNKNOWN: "Checking",
    Status.UP: "Up",
    Status.SLOW: "Slow",
    Status.DOWN: "Down",
    Status.NOT_INSTALLED: "Not installed",
}


def _app_out(app: AppEntry, prober: Prober, hostname: str) -> AppOut:
    result = prober.result(app.id)
    installed = result.status is not Status.NOT_INSTALLED
    return AppOut(
        id=app.id,
        name=app.name,
        description=app.description,
        icon=app.icon,
        status=result.status,
        status_label=STATUS_LABELS[result.status],
        checked_at=result.checked_at,
        url=app_url(app.host or hostname, app.scheme, app.port, app.path) if installed else None,
    )


def list_apps(registry: Registry, prober: Prober, hostname: str, refresh_seconds: float) -> AppsOut:
    """Every group that has apps, in registry order, with links for this visitor."""
    groups = []
    for group in registry.groups:
        apps = [_app_out(a, prober, hostname) for a in registry.apps if a.group == group.id]
        if apps:
            groups.append(GroupOut(id=group.id, name=group.name, apps=apps))
    return AppsOut(title=registry.title, refresh_seconds=refresh_seconds, groups=groups)
