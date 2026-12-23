"""Ask every app's health address whether it answers, and keep the last answer in memory."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

import httpx

from .registry import AppEntry
from .settings import Settings

log = logging.getLogger(__name__)


class Status(StrEnum):
    """What the last check of an app found."""

    UNKNOWN = "unknown"
    UP = "up"
    SLOW = "slow"
    DOWN = "down"
    NOT_INSTALLED = "not_installed"


@dataclass(frozen=True)
class ProbeResult:
    """The last answer of one app."""

    status: Status
    checked_at: datetime | None


NEVER_CHECKED = ProbeResult(Status.UNKNOWN, None)


def classify(*, answered: bool, elapsed_s: float, slow_after_s: float, expected: bool) -> Status:
    """Turn one check into a status.

    An app that does not answer is "down", unless it was never expected to be running.
    """
    if not answered:
        return Status.DOWN if expected else Status.NOT_INSTALLED
    return Status.SLOW if elapsed_s > slow_after_s else Status.UP


class Prober:
    """Checks the registry's apps and remembers the results."""

    def __init__(
        self,
        apps: list[AppEntry],
        settings: Settings,
        client: httpx.AsyncClient,
        unverified_client: httpx.AsyncClient,
    ) -> None:
        self._apps = apps
        self._settings = settings
        self._client = client
        self._unverified_client = unverified_client
        self._slots = asyncio.Semaphore(settings.probe_concurrency)
        self._results: dict[str, ProbeResult] = {}
        self.first_round_done = False

    def result(self, app_id: str) -> ProbeResult:
        """The last result for an app, or "unknown" before its first check."""
        return self._results.get(app_id, NEVER_CHECKED)

    def health_url(self, app: AppEntry) -> httpx.URL:
        """Where the app is checked: ``health_url``, else its port on the probe host."""
        if app.health_url:
            return httpx.URL(app.health_url)
        base = httpx.URL(
            scheme=app.scheme, host=self._settings.probe_host, port=app.health_port or app.port
        )
        return base.join(app.health)

    async def probe(self, app: AppEntry) -> ProbeResult:
        """Check one app now. Only a 2xx answer inside the timeout counts as answering."""
        client = self._client if app.tls_verify else self._unverified_client
        async with self._slots:
            started = time.perf_counter()
            try:
                async with asyncio.timeout(self._settings.probe_timeout_s):
                    # Streamed so that only the status line and headers are waited for.
                    async with client.stream("GET", self.health_url(app)) as response:
                        answered = response.is_success
            except (httpx.HTTPError, TimeoutError, OSError) as exc:
                log.debug("probe of %s failed: %s", app.id, type(exc).__name__)
                answered = False
            elapsed = time.perf_counter() - started
        status = classify(
            answered=answered,
            elapsed_s=elapsed,
            slow_after_s=self._settings.slow_after_s,
            expected=app.expected,
        )
        return ProbeResult(status, datetime.now(UTC))

    async def _check(self, app: AppEntry) -> None:
        result = await self.probe(app)
        previous = self.result(app.id).status
        if result.status is not previous:
            log.info("%s is %s (was %s)", app.id, result.status, previous)
        self._results[app.id] = result

    async def probe_all(self) -> None:
        """Check every app once; each result is stored as soon as it arrives."""
        async with asyncio.TaskGroup() as group:
            for app in self._apps:
                group.create_task(self._check(app))
        self.first_round_done = True

    async def run(self) -> None:
        """Check every app, wait the interval, repeat until cancelled."""
        while True:
            await self.probe_all()
            await asyncio.sleep(self._settings.probe_interval_s)
