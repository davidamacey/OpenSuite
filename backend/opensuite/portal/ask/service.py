"""One question: search, give the best moments to the model, stream its cited answer."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from prometheus_client import Histogram

from ..cameras import live_cameras
from ..errors import PortalError
from ..index import IndexReader, Window
from ..index.reader import STORE_ERRORS
from ..schemas import (
    AskCitations,
    AskDelta,
    AskDone,
    AskEvent,
    AskFailed,
    AskIn,
    MomentOut,
    SearchFilters,
)
from ..search.moments import Moment
from ..search.service import Search
from ..settings import PortalSettings
from . import LlmClient, LlmRefusedError, LlmUnavailableError
from .prompt import CitationFilter, block, camera_note, messages
from .recency import asks_for_newest, asks_for_pictures, shows_cameras, subject

log = logging.getLogger(__name__)

ASK_SECONDS = Histogram(
    "opensuite_ask_seconds",
    "Time to answer a question.",
    buckets=(0.5, 1, 2, 5, 10, 20, 40, 80, 160),
)
AROUND_S = 30.0
BUSY_RETRY_S = 5
NOTHING_FOUND = "I found nothing in the archive about that."


def _now() -> datetime:
    return datetime.now(UTC)


class AskGate:
    """The few places of one process; a question never waits for one."""

    def __init__(self, places: int) -> None:
        self._free = places

    @asynccontextmanager
    async def slot(self) -> AsyncIterator[None]:
        """Hold a place.

        Raises:
            PortalError: 429 ``busy`` when all are taken.
        """
        if self._free <= 0:
            message = "Other questions are being answered. Try again in a moment."
            raise PortalError(429, "busy", message, retry_after=BUSY_RETRY_S)
        self._free -= 1
        try:
            yield
        finally:
            self._free += 1


class Ask:
    """:class:`AskService`, built for one request."""

    def __init__(
        self,
        search: Search,
        reader: IndexReader,
        llm: LlmClient,
        gate: AskGate,
        settings: PortalSettings,
    ) -> None:
        self._search = search
        self._reader = reader
        self._llm = llm
        self._gate = gate
        self._settings = settings
        self.clock: Callable[[], datetime] = _now
        self._zone = ZoneInfo(settings.timezone)

    def slot(self) -> AbstractAsyncContextManager[None]:
        """Hold one of the few places."""
        return self._gate.slot()

    async def answer(self, question: AskIn, *, host: str) -> AsyncIterator[AskEvent]:
        """Citations first, then deltas, then done or failed. Failures are events."""
        with ASK_SECONDS.time():
            try:
                async for event in self._events(question, host):
                    yield event
            except LlmUnavailableError:
                yield AskFailed(code="llm_unavailable")
            except LlmRefusedError:
                yield AskFailed(code="llm_refused")
            except PortalError as error:
                yield AskFailed(code=error.code)
            except STORE_ERRORS as error:
                log.warning("question failed: %s", type(error).__name__)
                yield AskFailed(code="index_unavailable")

    async def _blocks(self, moments: list[Moment], shown: list[MomentOut]) -> list[str]:
        windows = [
            Window(m.asset.id, max(0.0, m.start_s - AROUND_S), m.end_s + AROUND_S) for m in moments
        ]
        lines = await self._reader.context(windows)
        pairs = zip(shown, lines, strict=True)
        return [
            block(number, moment, around, place=self._place(moment), zone=self._zone)
            for number, (moment, around) in enumerate(pairs, 1)
        ]

    def _place(self, moment: MomentOut) -> str:
        # Said at answer time too: the indexed words may predate the household naming the place.
        return self._settings.ring_place.strip() if moment.asset.app == "ring-detector" else ""

    async def _cameras(self, q: str, filters: SearchFilters) -> str:
        """What the model is told of the cameras, when the page shows them beside the answer."""
        if not shows_cameras(q, filters.app):
            return ""
        cameras, _ = await live_cameras(self._search.apps.adapters)
        place = self._settings.ring_place.strip()
        return camera_note(cameras, place=place, zone=self._zone)

    async def _newest(self, q: str, filters: SearchFilters) -> list[Moment]:
        """The newest moments the question is about; of anything, when none holds its words."""
        if asks_for_pictures(q) and not filters.kind:
            filters = filters.model_copy(update={"kind": ["photo", "video"]})
        # Half of the places: the best matches keep the rest.
        limit = (self._settings.ask_max_moments + 1) // 2
        words = subject(q)
        found = await self._search.newest(words, filters, limit)
        if not found and words:
            found = await self._search.newest("", filters, limit)
        return found

    async def _moments(self, q: str, filters: SearchFilters) -> list[Moment]:
        found, _ = await self._search.find(q, filters)
        if asks_for_newest(q):
            # An asset the search also found is shown at its best matching place.
            best: dict[int, Moment] = {}
            for moment in found:
                best.setdefault(moment.asset.id, moment)
            newest = [best.get(m.asset.id, m) for m in await self._newest(q, filters)]
            found = newest + [m for m in found if m not in newest]
        return found[: self._settings.ask_max_moments]

    async def _events(self, question: AskIn, host: str) -> AsyncIterator[AskEvent]:
        q = question.q.replace("\0", "")
        moments = await self._moments(q, question.filters)
        shown = await self._search.describe(q, moments, host)
        yield AskCitations(moments=shown)
        if not moments:
            yield AskDelta(text=NOTHING_FOUND)
            yield AskDone(cited=[])
            return
        if not await self._llm.available():
            raise LlmUnavailableError
        blocks = await self._blocks(moments, shown)
        citations = CitationFilter(len(moments))
        cameras = await self._cameras(q, question.filters)
        now = self.clock().astimezone(self._zone)
        asked = messages(q, blocks, now, cameras=cameras)
        async for piece in self._llm.stream(asked):
            if text := citations.feed(piece):
                yield AskDelta(text=text)
        if rest := citations.flush():
            yield AskDelta(text=rest)
        yield AskDone(cited=citations.cited)
