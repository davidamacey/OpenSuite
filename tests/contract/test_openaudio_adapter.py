"""The OpenAudio adapter against its fake: what is indexed, what is linked and what is refused."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import AnyHttpUrl

from opensuite.portal.producers.base import (
    ProducerAuthFailed,
    ProducerError,
    ProducerNotFound,
    ProducerRateLimited,
    ProducerShapeError,
    ProducerUnavailable,
)
from opensuite.portal.producers.models import AssetDoc, AssetLink, AssetRef, ItemDoc, LiveHit
from opensuite.portal.producers.openaudio import OpenAudioAdapter, create_adapters
from opensuite.portal.settings import PortalSettings
from tests.fakes.openaudio import build_app, load

KITCHEN = "00000000-0000-7000-8000-000000000001"
GARDEN = "00000000-0000-7000-8000-000000000002"
BROKEN = "00000000-0000-7000-8000-000000000003"
ANA = "00000000-0000-7000-8000-000000000021"
TOKEN = "reader-token-for-this-test"
Handler = Callable[[httpx.Request], httpx.Response]


class Recorder(httpx.AsyncBaseTransport):
    """Keeps every request that was sent on."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self.inner = inner
        self.sent: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(request)
        return await self.inner.handle_async_request(request)


def settings(**over: Any) -> PortalSettings:
    values: dict[str, Any] = {
        "oa_url": AnyHttpUrl("http://openaudio.test:5474"),
        "oa_max_rps": 100,
    }
    return PortalSettings(**values | over)


@asynccontextmanager
async def adapter(
    transport: httpx.AsyncBaseTransport | None = None, **over: Any
) -> AsyncIterator[OpenAudioAdapter]:
    built = OpenAudioAdapter(
        settings(**over), transport=transport or httpx.ASGITransport(build_app(page_size=2))
    )
    try:
        yield built
    finally:
        await built.aclose()


def answering(handler: Handler) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


def ref(external_id: str = KITCHEN) -> AssetRef:
    return AssetRef(external_id=external_id, kind="audio", fingerprint="")


async def fetched(external_id: str = KITCHEN) -> AssetDoc:
    async with adapter() as oa:
        return await oa.fetch(ref(external_id))


def items(doc: AssetDoc, kind: str) -> list[ItemDoc]:
    return [item for track in doc.tracks if track.kind == kind for item in track.items]


async def listed(oa: OpenAudioAdapter) -> list[AssetRef]:
    return [found async for found in oa.enumerate({}) if isinstance(found, AssetRef)]


async def test_every_recording_is_listed_across_pages() -> None:
    recorder = Recorder(httpx.ASGITransport(build_app(page_size=2)))

    async with adapter(recorder) as oa:
        refs = await listed(oa)

    assert [(r.external_id, r.kind, r.group) for r in refs] == [
        (KITCHEN, "audio", ""),
        (GARDEN, "audio", ""),
        (BROKEN, "audio", ""),
    ]
    assert [r.url.params.get("cursor") for r in recorder.sent] == [None, "2"]
    assert {r.url.params["limit"] for r in recorder.sent} == {"200"}


@pytest.mark.parametrize(
    ("change", "differs"),
    [
        ({}, False),
        ({"analyses": ["vad", "events", "transcription"]}, False),
        ({"updated_at": "2026-11-05T00:00:00Z"}, True),
        ({"status": "ingesting"}, True),
        ({"analyses": ["transcription", "events", "vad", "emotion"]}, True),
    ],
)
async def test_the_fingerprint_follows_update_status_and_analyses(
    change: dict[str, Any], differs: bool
) -> None:
    row = load("recordings")[0]

    def page(value: dict[str, Any]) -> httpx.MockTransport:
        return answering(lambda _: httpx.Response(200, json={"items": [value]}))

    async with adapter(page(row)) as before, adapter(page(row | change)) as after:
        first, second = await listed(before), await listed(after)

    assert (first[0].fingerprint != second[0].fingerprint) is differs


async def test_a_recording_is_fetched_from_its_id_and_kind_alone() -> None:
    doc = await fetched()

    assert (doc.external_id, doc.kind, doc.title) == (KITCHEN, "audio", "Sunday kitchen")
    assert doc.duration_s == 182.5
    assert doc.captured_at == datetime(2026, 11, 3, 10, 15, 0, 123456, tzinfo=UTC)
    assert doc.link == {"duration_s": "182.5"}
    assert sorted((track.kind, track.model) for track in doc.tracks) == [
        ("caption", "voxtral-mini-3b"),
        ("emotion", "emotion2vec/emotion2vec_plus_large"),
        ("event", "mispeech/ced-base"),
        ("label", ""),
        ("transcript", "whisper-v3"),
    ]


async def test_transcript_lines_carry_words_speaker_person_and_origin() -> None:
    lines = items(await fetched(), "transcript")

    assert [(i.start_s, i.end_s, i.text, i.speaker, i.person_external_id) for i in lines] == [
        (0.5, 4.0, "we should plant the tomatoes", "Ana", ANA),
        (4.5, 8.0, "and water them tomorrow", "Guest", None),
        (8.5, 9.0, "mm", None, None),
    ]
    assert [i.origin for i in lines] == ["model", "edited", "model"]


async def test_sounds_emotions_labels_and_captions_are_mapped() -> None:
    doc = await fetched()

    assert [(i.label, i.text, i.confidence) for i in items(doc, "event")] == [
        ("Dog bark", "", 0.72)
    ]
    assert [(i.label, i.speaker, i.person_external_id) for i in items(doc, "emotion")] == [
        ("happy", "Ana", ANA)
    ]
    assert [(i.label, i.origin) for i in items(doc, "label")] == [("Grandma laughing", "human")]
    assert [(i.text, i.label) for i in items(doc, "caption")] == [
        ("Two people talk in a kitchen while a dog barks.", None)
    ]


async def test_speakers_are_asked_only_when_something_names_one() -> None:
    recorder = Recorder(httpx.ASGITransport(build_app(page_size=2)))

    async with adapter(recorder) as oa:
        doc = await oa.fetch(ref(GARDEN))

    assert [(t.kind, len(t.items)) for t in doc.tracks] == [("event", 1)]
    assert not [r for r in recorder.sent if r.url.path.endswith("/speakers")]


async def test_a_recording_without_audio_still_has_its_title() -> None:
    doc = await fetched(BROKEN)

    assert (doc.title, doc.duration_s, doc.link, doc.tracks) == ("Broken upload", None, {}, ())


async def test_a_deleted_recording_is_not_found() -> None:
    with pytest.raises(ProducerNotFound):
        await fetched("00000000-0000-7000-8000-000000000999")


async def test_named_people_are_the_identities() -> None:
    async with adapter() as oa:
        people = [(p.external_id, p.name) async for p in oa.people()]

    assert people[0] == (ANA, "Ana")
    assert [name for _, name in people] == ["Ana", "Rui", "Grandpa"]


async def test_live_search_ranks_time_ranges_by_score() -> None:
    async with adapter() as oa:
        hits = await oa.live_search("a dog barks", 10)
        first_two = await oa.live_search("a dog barks", 2)

    assert hits == [
        LiveHit(external_id=KITCHEN, start_s=2.0, end_s=12.0, score=0.41),
        LiveHit(external_id=GARDEN, start_s=0.0, end_s=10.0, score=0.3),
        LiveHit(external_id=KITCHEN, start_s=60.0, end_s=70.0, score=0.12),
    ]
    assert first_two is not None
    assert [h.external_id for h in first_two] == [KITCHEN, GARDEN]


async def test_live_search_never_asks_for_more_than_the_app_gives() -> None:
    async with adapter() as oa:
        assert await oa.live_search("a dog barks", 500)


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(401), ProducerAuthFailed),
        (httpx.Response(429, headers={"Retry-After": "7"}), ProducerRateLimited),
        (httpx.Response(503), ProducerUnavailable),
        (httpx.Response(200, json={"items": [{"name": "no id"}]}), ProducerShapeError),
        (httpx.Response(200, text="<html>"), ProducerShapeError),
    ],
)
async def test_a_bad_answer_maps_to_one_error(
    response: httpx.Response, error: type[ProducerError]
) -> None:
    async with adapter(answering(lambda _: response)) as oa:
        with pytest.raises(error) as raised:
            await listed(oa)

    if isinstance(raised.value, ProducerRateLimited):
        assert raised.value.retry_after == 7


async def test_an_impossible_time_is_a_shape_error_that_quotes_nothing() -> None:
    row = load("recordings")[1]
    line = load("annotations")[KITCHEN][2] | {"start_s": 9.0, "end_s": 1.0, "speaker_id": None}

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/annotations"):
            return httpx.Response(200, json={"items": [line]})
        return httpx.Response(200, json=row)

    async with adapter(answering(answer)) as oa:
        with pytest.raises(ProducerShapeError) as raised:
            await oa.fetch(ref(GARDEN))

    assert "tomatoes" not in str(raised.value)
    assert raised.value.__suppress_context__


async def test_a_cursor_that_repeats_stops_the_walk() -> None:
    row = load("recordings")[0]
    page = {"items": [row], "next_cursor": "again"}

    async with adapter(answering(lambda _: httpx.Response(200, json=page))) as oa:
        with pytest.raises(ProducerShapeError):
            await listed(oa)


async def test_there_is_no_thumbnail() -> None:
    async with adapter() as oa:
        with pytest.raises(ProducerNotFound):
            await oa.thumbnail(KITCHEN)


@pytest.mark.parametrize(
    ("duration", "t", "window"),
    [
        ("182.5", None, "start_s=0&end_s=60"),
        ("182.5", 12.3456, "start_s=12.345&end_s=72.345"),
        ("182.5", 170.0, "start_s=170&end_s=182.5"),
        ("182.5", 500.0, "start_s=181.5&end_s=182.5"),
        ("0.4", 3.0, "start_s=0&end_s=0.4"),
    ],
)
async def test_the_preview_is_an_excerpt_from_the_moment_inside_the_recording(
    duration: str, t: float | None, window: str
) -> None:
    link = AssetLink(external_id=KITCHEN, kind="audio", link={"duration_s": duration})

    async with adapter() as oa:
        media = await oa.media(link, t)

    assert media is not None
    assert (media.kind, media.url.app_id) == ("audio", "openaudio")
    assert media.url.path == f"/api/v1/recordings/{KITCHEN}/excerpt?{window}"


@pytest.mark.parametrize("link", [{}, {"duration_s": "0"}, {"duration_s": "soon"}])
async def test_there_is_no_preview_without_a_known_length(link: dict[str, str]) -> None:
    async with adapter() as oa:
        assert await oa.media(AssetLink(external_id=KITCHEN, kind="audio", link=link), 1) is None


@pytest.mark.parametrize(
    ("t", "path"),
    [
        (None, f"/r/{KITCHEN}"),
        (0.0, f"/r/{KITCHEN}?t=0"),
        (12345.6789, f"/r/{KITCHEN}?t=12345.679"),
    ],
)
async def test_the_open_link_carries_the_second(t: float | None, path: str) -> None:
    async with adapter() as oa:
        link = oa.open_link(AssetLink(external_id=KITCHEN, kind="audio"), t)

    assert (link.app_id, link.path) == ("openaudio", path)


async def test_an_identifier_cannot_change_the_open_link() -> None:
    async with adapter() as oa:
        link = oa.open_link(AssetLink(external_id="../x?a=b", kind="audio"), None)

    assert link.path == "/r/..%2Fx%3Fa%3Db"


async def test_no_credential_is_sent_while_the_app_has_none() -> None:
    recorder = Recorder(httpx.ASGITransport(build_app()))

    async with adapter(recorder) as oa:
        await listed(oa)

    assert "Authorization" not in recorder.sent[0].headers
    assert recorder.sent[0].headers["Host"] == "openaudio.test:5474"


async def test_a_token_file_and_a_host_name_are_sent_when_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "token").write_text(f"{TOKEN}\n", encoding="utf-8")
    monkeypatch.setenv("OPENSUITE_OA_TOKEN_FILE", str(tmp_path / "token"))
    recorder = Recorder(httpx.ASGITransport(build_app(token=TOKEN)))

    async with adapter(recorder, oa_host_header="audio.example.test") as oa:
        refs = await listed(oa)
        media = await oa.media(
            AssetLink(external_id=KITCHEN, kind="audio", link={"duration_s": "9"}), 0
        )

    assert len(refs) == 3
    assert recorder.sent[0].headers["Authorization"] == f"Bearer {TOKEN}"
    assert recorder.sent[0].headers["Host"] == "audio.example.test"
    assert media is None, "a browser cannot send the token, so no player is offered"


async def test_only_reads_of_the_known_routes_are_made() -> None:
    recorder = Recorder(httpx.ASGITransport(build_app(page_size=2)))

    async with adapter(recorder) as oa:
        for found in await listed(oa):
            await oa.fetch(found)
        assert [p async for p in oa.people()]
        await oa.live_search("tomatoes", 5)

    assert {r.method for r in recorder.sent} == {"GET"}
    assert {
        r.url.path.replace(KITCHEN, "{id}").replace(GARDEN, "{id}").replace(BROKEN, "{id}")
        for r in recorder.sent
    } == {
        "/api/v1/recordings",
        "/api/v1/recordings/{id}",
        "/api/v1/recordings/{id}/annotations",
        "/api/v1/recordings/{id}/speakers",
        "/api/v1/identities",
        "/api/v1/search",
    }


async def test_logs_hold_no_token_query_or_content(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / "token").write_text(TOKEN, encoding="utf-8")
    monkeypatch.setenv("OPENSUITE_OA_TOKEN_FILE", str(tmp_path / "token"))
    caplog.set_level(logging.DEBUG)

    async with adapter(httpx.ASGITransport(build_app(token=TOKEN))) as oa:
        for found in await listed(oa):
            await oa.fetch(found)
        assert [p async for p in oa.people()]
        await oa.live_search("where is the secret cake", 5)

    assert "GET /api/v1/recordings/{recording_id}/annotations 200" in caplog.text
    for private in (TOKEN, "secret cake", "tomatoes", "Sunday kitchen", "Grandpa", KITCHEN):
        assert private not in caplog.text


async def test_there_is_one_adapter_for_the_whole_app() -> None:
    built = create_adapters(settings())

    assert [(a.key, a.account) for a in built] == [("openaudio", "library")]
    await built[0].aclose()
