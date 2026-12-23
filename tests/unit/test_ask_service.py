"""Questions: the order of events, a model that is off or slow, and the two places."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx2
import pytest
from sqlalchemy.exc import OperationalError
from test_cameras import FakeCameras
from test_fusion import FakeAdapter, MemoryReader, asset, candidate, search_service, settings

from opensuite.portal.ask import LlmRefusedError, LlmUnavailableError, Message
from opensuite.portal.ask.llm import OpenAiLlm
from opensuite.portal.ask.service import Ask, AskGate
from opensuite.portal.errors import PortalError
from opensuite.portal.index import ItemRow, Window
from opensuite.portal.schemas import AskEvent, AskIn, SearchFilters

MESSAGES = [Message("system", "rules"), Message("user", "question")]
NOW = datetime(2026, 12, 24, 3, 5, tzinfo=UTC)


class FakeLlm:
    def __init__(self, *pieces: str, up: bool = True, fail_after: int | None = None) -> None:
        self.pieces = pieces
        self.up = up
        self.fail_after = fail_after
        self.asked: list[Sequence[Message]] = []

    async def available(self) -> bool:
        return self.up

    async def stream(self, messages: Sequence[Message]) -> AsyncIterator[str]:
        self.asked.append(messages)
        for number, piece in enumerate(self.pieces):
            if number == self.fail_after:
                raise LlmUnavailableError
            yield piece


def reader_with_a_line() -> MemoryReader:
    line = ItemRow(UUID(int=9), "transcript", 100.0, 104.0, "the kettle", None, "Ann")
    found = [candidate(1, asset(1), 100), candidate(2, asset(2), 10)]
    return MemoryReader(lexical=found, items=[line])


def ask_service(
    reader: MemoryReader, llm: FakeLlm, *adapters: FakeAdapter, **values: object
) -> Ask:
    search = search_service(reader, *adapters, **values)
    service = Ask(search, reader, llm, AskGate(2), settings(**values))
    service.clock = lambda: NOW
    return service


async def events(service: Ask, q: str = "kettle") -> list[AskEvent]:
    return [e async for e in service.answer(AskIn(q=q), host="nas.test")]


async def test_citations_come_first_then_the_answer_then_what_it_cited() -> None:
    reader, llm = reader_with_a_line(), FakeLlm("Ann [1", "] boiled it [7].")

    got = await events(ask_service(reader, llm))

    assert [e.type for e in got] == ["citations", "delta", "delta", "done"]
    assert got[0].type == "citations"
    assert [m.asset.id.int for m in got[0].moments] == [1, 2]
    assert "".join(e.text for e in got if e.type == "delta") == "Ann [1] boiled it ."
    assert got[-1].type == "done"
    assert got[-1].cited == [1]
    assert "the kettle" in llm.asked[0][1].content


async def test_the_context_is_thirty_seconds_around_each_moment_in_one_read() -> None:
    reader = reader_with_a_line()

    await events(ask_service(reader, FakeLlm("ok")))

    assert reader.windows == [Window(1, 70, 132), Window(2, 0, 42)]


async def test_no_more_moments_than_asked_for_are_cited() -> None:
    got = await events(ask_service(reader_with_a_line(), FakeLlm("ok"), ask_max_moments=1))

    assert got[0].type == "citations"
    assert len(got[0].moments) == 1


@pytest.mark.parametrize(
    ("llm", "kinds"),
    [
        (FakeLlm("never", up=False), ["citations", "error"]),
        (FakeLlm("never", fail_after=0), ["citations", "error"]),
        (FakeLlm("Ann ", "did", fail_after=1), ["citations", "delta", "error"]),
    ],
)
async def test_a_resting_model_still_leaves_the_moments(llm: FakeLlm, kinds: list[str]) -> None:
    got = await events(ask_service(reader_with_a_line(), llm))

    assert [e.type for e in got] == kinds
    assert got[-1].type == "error"
    assert got[-1].code == "llm_unavailable"


async def test_a_refused_question_is_told_and_the_moments_stay() -> None:
    class Refusing(FakeLlm):
        async def stream(self, messages: Sequence[Message]) -> AsyncIterator[str]:
            yield "No"
            raise LlmRefusedError

    got = await events(ask_service(reader_with_a_line(), Refusing()))

    assert [e.type for e in got] == ["citations", "delta", "error"]
    assert got[-1].type == "error"
    assert got[-1].code == "llm_refused"


async def test_a_ring_moment_names_the_place_even_when_its_words_do_not() -> None:
    camera = asset(1, producer="ring-detector", kind="video", title="motion (Side camera)")
    reader = MemoryReader(
        lexical=[candidate(1, camera, None, kind="caption"), candidate(2, asset(2), 10)]
    )
    llm = FakeLlm("ok")

    await events(ask_service(reader, llm, ring_place="the cabin"))

    blocks = llm.asked[0][1].content.split("\n\n")
    assert [("place: the cabin" in b) for b in blocks[1:3]] == [True, False]


async def test_the_model_is_told_the_time_on_the_household_clock() -> None:
    llm = FakeLlm("ok")

    await events(ask_service(reader_with_a_line(), llm, timezone="America/New_York"))

    sent = llm.asked[0][1].content
    assert "Today is Wednesday 23 December 2026 and the time is 22:05 (America/New_York)." in sent
    assert "| Sun 2026-03-01 07:00 |" in sent  # captured 12:00 UTC


def cited_assets(got: list[AskEvent]) -> list[int]:
    assert got[0].type == "citations"
    return [moment.asset.id.int for moment in got[0].moments]


def a_week_of_moments(*newest: int) -> MemoryReader:
    """Words match assets 1 to 6, best first; ``newest`` are the latest by time."""
    found = [candidate(n, asset(n), 10) for n in range(1, 7)]
    recent = [candidate(100 + n, asset(n), 10) for n in newest]
    reader = MemoryReader(lexical=found)
    reader.recent = recent
    return reader


async def test_a_question_about_the_latest_gets_the_newest_first() -> None:
    reader = a_week_of_moments(9, 5)

    got = await events(ask_service(reader, FakeLlm("ok"), ask_max_moments=4), "latest at the cabin")

    assert cited_assets(got) == [9, 5, 1, 2]
    assert reader.recent_asked == [("at the cabin", [])]


async def test_half_the_places_stay_with_the_best_matches() -> None:
    reader = a_week_of_moments(9, 8, 7)

    got = await events(ask_service(reader, FakeLlm("ok"), ask_max_moments=4), "latest kettle")

    assert cited_assets(got) == [9, 8, 1, 2]


async def test_the_latest_picture_is_looked_for_among_photos_and_videos() -> None:
    reader = a_week_of_moments(9)

    await events(ask_service(reader, FakeLlm("ok")), "latest picture of the cabin")

    assert reader.recent_asked == [("of the cabin", ["photo", "video"])]


async def test_with_no_newest_match_the_newest_of_anything_is_given() -> None:
    class Unmatched(MemoryReader):
        async def newest(
            self, words: str, filters: SearchFilters, limit: int, external_prefix: str = ""
        ) -> Any:
            self.recent_asked.append((words, list(filters.kind)))
            return [] if words else [candidate(1, asset(3), 10)]

    reader = Unmatched()

    got = await events(ask_service(reader, FakeLlm("ok")), "who visited yesterday")

    assert cited_assets(got) == [3]
    assert [words for words, _ in reader.recent_asked] == ["who visited", ""]


async def test_other_questions_keep_the_order_of_the_search() -> None:
    reader = a_week_of_moments(9)

    got = await events(ask_service(reader, FakeLlm("ok"), ask_max_moments=2))

    assert cited_assets(got) == [1, 2]
    assert reader.recent_asked == []


@pytest.mark.parametrize(
    ("q", "told"), [("latest at the cabin", True), ("who boiled the kettle", False)]
)
async def test_the_model_is_told_of_the_cameras_when_the_page_shows_them(
    q: str, told: bool
) -> None:
    cameras, llm = FakeCameras(), FakeLlm("ok")

    await events(ask_service(reader_with_a_line(), llm, cameras, ring_place="the cabin"), q)

    sent = llm.asked[0][1].content
    assert ("- Porch camera: latest picture Tue 2026-12-15 18:40" in sent) is told
    assert ("cameras" in cameras.asked) is told


async def test_with_nothing_found_the_model_is_not_asked() -> None:
    llm = FakeLlm("made up")

    got = await events(ask_service(MemoryReader(), llm))

    assert [e.type for e in got] == ["citations", "delta", "done"]
    assert llm.asked == []


async def test_a_busy_index_is_told_in_the_stream() -> None:
    class Busy(MemoryReader):
        async def lexical(self, q: str, filters: SearchFilters, limit: int) -> Any:
            raise OperationalError("select", {}, Exception())

    got = await events(ask_service(Busy(), FakeLlm()))

    assert [(e.type, getattr(e, "code", None)) for e in got] == [("error", "index_unavailable")]


async def test_a_third_question_is_told_to_wait_until_a_place_is_free() -> None:
    gate = AskGate(2)

    async with gate.slot(), gate.slot():
        with pytest.raises(PortalError) as refused:
            async with gate.slot():
                pass
    async with gate.slot():
        again = True

    assert (refused.value.status, refused.value.code) == (429, "busy")
    assert refused.value.retry_after
    assert again


def chunk(**delta: str) -> bytes:
    body = {
        "id": "c",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": "m",
        "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
    }
    return f"data: {json.dumps(body)}\n\n".encode()


class Server:
    """A language model server behind the real client."""

    def __init__(self, *chunks: bytes, pause_s: float = 0, status: int = 200) -> None:
        self.chunks = chunks
        self.pause_s = pause_s
        self.status = status
        self.requests: list[httpx2.Request] = []

    async def handle(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if request.url.path.endswith("/models"):
            return httpx2.Response(self.status, json={"object": "list", "data": []})

        async def body() -> AsyncIterator[bytes]:
            for piece in self.chunks:
                yield piece
                await asyncio.sleep(self.pause_s)
            yield b"data: [DONE]\n\n"

        headers = {"content-type": "text/event-stream"}
        return httpx2.Response(self.status, headers=headers, content=body())

    def client(self, **values: object) -> OpenAiLlm:
        transport = httpx2.MockTransport(self.handle)
        config = settings(llm_provider="openai", **values)
        return OpenAiLlm(config, httpx2.AsyncClient(transport=transport))


async def answer_of(llm: OpenAiLlm) -> list[str]:
    async with asyncio.timeout(5):
        return [piece async for piece in llm.stream(MESSAGES)]


async def test_only_the_answer_is_passed_on_and_the_model_keeps_its_sampling() -> None:
    server = Server(chunk(role="assistant"), chunk(reasoning_content="hmm"), chunk(content="Ann."))

    assert await answer_of(server.client()) == ["Ann."]
    sent = json.loads(server.requests[0].content)
    assert (sent["stream"], sent["reasoning_effort"], sent["max_completion_tokens"]) == (
        True,
        "low",
        800,
    )
    assert "temperature" not in sent
    assert server.requests[0].headers["authorization"] == "Bearer none"


@pytest.mark.parametrize(
    ("server", "limits"),
    [
        (Server(chunk(role="assistant"), pause_s=2), {"llm_first_token_timeout_s": 0.05}),
        (Server(chunk(content="a"), chunk(content="b"), pause_s=2), {"llm_timeout_s": 0.1}),
        (Server(status=503), {}),
    ],
)
async def test_a_slow_or_failing_server_is_unavailable_after_one_try(
    server: Server, limits: dict[str, float]
) -> None:
    with pytest.raises(LlmUnavailableError):
        await answer_of(server.client(**limits))

    assert len(server.requests) == 1


async def test_being_up_is_checked_once_in_a_while() -> None:
    up, down = Server(), Server(status=500)
    llm = up.client()

    assert [await llm.available(), await llm.available()] == [True, True]
    assert await down.client().available() is False
    assert (len(up.requests), len(down.requests)) == (1, 1)
