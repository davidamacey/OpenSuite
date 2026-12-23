"""The OpenTranscribe adapter against its fake: mapping, paging, sign-in, errors and links."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import httpx
import pytest
from fastapi import FastAPI
from pydantic import AnyHttpUrl, SecretStr

from opensuite.portal.producers import opentranscribe
from opensuite.portal.producers.base import (
    AssetSkipped,
    ProducerAdapter,
    ProducerAuthFailed,
    ProducerError,
    ProducerNotFound,
    ProducerRateLimited,
    ProducerShapeError,
    ProducerUnavailable,
)
from opensuite.portal.producers.models import (
    AppPath,
    AssetDoc,
    AssetLink,
    AssetRef,
    FoldedRef,
    GroupRef,
    ItemDoc,
    PersonDoc,
    RemovedRef,
)
from opensuite.portal.settings import MissingSecretError, PortalSettings
from tests.fakes.opentranscribe import THUMBNAIL, build_app

VIDEO = "11111111-1111-4111-8111-111111111111"
CALL = "22222222-2222-4222-8222-222222222222"
PROCESSING = "33333333-3333-4333-8333-333333333333"
WITHHELD = "44444444-4444-4444-8444-444444444444"
MISSING = "99999999-9999-4999-8999-999999999999"
PASSWORD = "reader-pass-phrase"


def settings(**over: object) -> PortalSettings:
    values: dict[str, object] = {
        "ot_url": AnyHttpUrl("http://opentranscribe.test:8080"),
        "ot_username": "reader@example.com",
        "ot_password": SecretStr(PASSWORD),
        "ot_max_rps": 100,
    }
    return PortalSettings.model_validate(values | over)


@asynccontextmanager
async def reading(
    transport: httpx.AsyncBaseTransport, **over: object
) -> AsyncIterator[ProducerAdapter]:
    [adapter] = opentranscribe.create_adapters(settings(**over), transport=transport)
    try:
        yield adapter
    finally:
        await adapter.aclose()


@asynccontextmanager
async def against(app: FastAPI, **over: object) -> AsyncIterator[ProducerAdapter]:
    async with reading(httpx.ASGITransport(app=app), **over) as adapter:
        yield adapter


def answering(response: Callable[[httpx.Request], httpx.Response]) -> httpx.MockTransport:
    """A producer whose sign-in works and whose reads answer with ``response``."""

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"access_token": "t", "token_type": "bearer"})
        return response(request)

    return httpx.MockTransport(handle)


async def refs(adapter: ProducerAdapter) -> list[AssetRef | GroupRef | FoldedRef | RemovedRef]:
    return [ref async for ref in adapter.enumerate({})]


async def people(adapter: ProducerAdapter) -> list[PersonDoc]:
    return [person async for person in adapter.people()]


def ref(external_id: str) -> AssetRef:
    """A reference as the rolling refresh makes it: from the index, with no listing behind it."""
    return AssetRef(external_id=external_id, kind="recording", fingerprint="")


def items(doc: AssetDoc, kind: str) -> tuple[ItemDoc, ...]:
    [track] = [track for track in doc.tracks if track.kind == kind]
    return track.items


def paths(app: FastAPI) -> list[str]:
    return [path for _, path, _ in app.state.requests]


async def test_every_page_of_files_is_enumerated() -> None:
    app = build_app(page_size=2)

    async with against(app) as adapter:
        found = await refs(adapter)

    assert [(r.external_id, r.kind) for r in found if isinstance(r, AssetRef)] == [
        (VIDEO, "video"),
        (CALL, "recording"),
        (PROCESSING, "recording"),
        (WITHHELD, "recording"),
    ]
    listings = [query for _, path, query in app.state.requests if path == "/api/files"]
    assert listings[0] == {"ownership": "all", "sort_by": "upload_time", "limit": "100"}
    assert [query.get("cursor") for query in listings] == [None, "2"]


@pytest.mark.parametrize(
    ("field", "value"),
    [("title", "Roof"), ("status", "error"), ("duration", 7.0), ("upload_time", "2026-01-01")],
)
async def test_the_fingerprint_changes_with_what_the_listing_shows(
    field: str, value: object
) -> None:
    app = build_app()

    async with against(app) as adapter:
        before = await refs(adapter)
        app.state.files[0][field] = value
        after = await refs(adapter)

    changed = [a != b for a, b in zip(before, after, strict=True)]
    assert changed == [True, False, False, False]


async def test_a_listing_that_repeats_its_cursor_is_refused_not_cut_short() -> None:
    page = {"items": [], "next_cursor": "again"}

    async with reading(answering(lambda _: httpx.Response(200, json=page))) as adapter:
        with pytest.raises(ProducerShapeError, match="does not end"):
            await refs(adapter)


async def test_a_recording_is_fetched_from_its_id_alone() -> None:
    async with against(build_app()) as adapter:
        doc = await adapter.fetch(ref(VIDEO))

    assert (doc.external_id, doc.kind, doc.title) == (VIDEO, "video", "Budget meeting")
    assert doc.duration_s == 1830.5
    assert doc.captured_at == datetime(2026, 11, 2, 17, 0, tzinfo=UTC)
    assert [track.kind for track in doc.tracks] == ["transcript", "summary"]


async def test_a_file_without_a_title_or_a_recorded_date_uses_the_name_and_upload() -> None:
    app = build_app()
    app.state.files[1]["upload_time"] = "2026-10-20T09:00:00"  # no zone: OpenTranscribe is UTC

    async with against(app) as adapter:
        doc = await adapter.fetch(ref(CALL))

    assert (doc.kind, doc.title) == ("recording", "kitchen-call.m4a")
    assert doc.captured_at == datetime(2026, 10, 20, 9, 0, tzinfo=UTC)
    assert items(doc, "summary") == ()


async def test_the_transcript_has_times_speakers_and_people_over_every_page() -> None:
    async with against(build_app(page_size=2)) as adapter:
        doc = await adapter.fetch(ref(VIDEO))

    alex = "e0000000-0000-4000-8000-000000000001"
    assert [
        (i.start_s, i.end_s, i.speaker, i.person_external_id, i.text)
        for i in items(doc, "transcript")
    ] == [
        (0.0, 4.2, "Alex", alex, "Let us look at the roof quote."),
        (4.2, 9.0, None, None, "It is higher than last year."),
        (9.5, 12.0, None, None, "Someone in the back agrees."),
        (12.0, 15.0, "Alex", alex, "We decide in March."),
    ]


async def test_the_summary_becomes_untimed_items_of_its_sections() -> None:
    async with against(build_app()) as adapter:
        doc = await adapter.fetch(ref(VIDEO))

    assert [(i.label, i.text, i.start_s) for i in items(doc, "summary")] == [
        ("In short", "The roof is repaired in spring.", None),
        ("Summary", "The family compared two roof quotes.", None),
        ("Topic", "Roof quotes; The new quote is higher", None),
        ("Decision", "Wait for a third quote", None),
        ("Action item", "Ask the roofer; Alex", None),
        ("Open questions", "Is the gutter included?", None),
    ]


async def test_a_pending_redaction_leaves_the_file_for_a_later_pass() -> None:
    async with against(build_app()) as adapter:
        with pytest.raises(AssetSkipped):
            await adapter.fetch(ref(WITHHELD))


async def test_a_file_still_being_processed_is_left_and_its_transcript_not_read() -> None:
    app = build_app()

    async with against(app) as adapter:
        with pytest.raises(AssetSkipped):
            await adapter.fetch(ref(PROCESSING))

    assert f"/api/files/{PROCESSING}/segments" not in paths(app)


async def test_a_file_that_is_gone_is_not_found() -> None:
    async with against(build_app()) as adapter:
        with pytest.raises(ProducerNotFound):
            await adapter.fetch(ref(MISSING))


async def test_every_page_of_speaker_profiles_is_a_person() -> None:
    async with against(build_app(page_size=2)) as adapter:
        found = await people(adapter)

    assert [p.name for p in found] == ["Alex", "Sam", "Robin"]
    assert found[0].external_id == "e0000000-0000-4000-8000-000000000001"


async def test_one_sign_in_serves_many_reads_and_only_the_sign_in_writes() -> None:
    app = build_app()

    async with against(app) as adapter:
        await refs(adapter)
        await adapter.fetch(ref(VIDEO))
        await people(adapter)
        await adapter.thumbnail(VIDEO)

    writes = [(method, path) for method, path, _ in app.state.requests if method != "GET"]
    assert writes == [("POST", "/api/auth/login")]


async def test_a_refused_token_is_replaced_by_signing_in_once_more() -> None:
    app = build_app()

    async with against(app) as adapter:
        await people(adapter)
        app.state.tokens.clear()
        found = await people(adapter)

    assert len(found) == 3
    assert app.state.sign_ins == 2
    assert not any("refresh" in path for path in paths(app))


async def test_an_expired_token_is_replaced_before_it_is_sent() -> None:
    app = build_app(token_lifetime_s=30)  # inside the margin: old as soon as it is issued

    async with against(app) as adapter:
        await people(adapter)
        await people(adapter)

    assert paths(app) == ["/api/auth/login", "/api/speaker-profiles/profiles"] * 2


async def test_a_wrong_password_fails_without_a_second_try() -> None:
    app = build_app(password="another")

    async with against(app) as adapter:
        with pytest.raises(ProducerAuthFailed):
            await people(adapter)

    assert paths(app) == ["/api/auth/login"]


async def test_a_refused_password_is_not_tried_again_at_once() -> None:
    app = build_app(password="another")

    async with against(app) as adapter:
        for _ in range(5):  # OpenTranscribe locks an account after a few wrong passwords
            with pytest.raises(ProducerAuthFailed):
                await adapter.thumbnail(VIDEO)

    assert paths(app) == ["/api/auth/login"]


async def test_an_account_that_wants_a_second_factor_is_an_auth_failure() -> None:
    answer = {"mfa_required": True, "mfa_token": "x"}
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=answer))

    async with reading(transport) as adapter:
        with pytest.raises(ProducerAuthFailed):
            await people(adapter)


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(403), ProducerAuthFailed),
        (httpx.Response(429, headers={"Retry-After": "12"}), ProducerRateLimited),
        (httpx.Response(503), ProducerUnavailable),
        (httpx.Response(200, json={"items": [{"uuid": "x"}]}), ProducerShapeError),
        (httpx.Response(200, json={"items": []}), ProducerShapeError),  # no next_cursor
    ],
)
async def test_a_bad_answer_maps_to_a_producer_error(
    response: httpx.Response, error: type[ProducerError]
) -> None:
    async with reading(answering(lambda _: response)) as adapter:
        with pytest.raises(error) as caught:
            await refs(adapter)

    if isinstance(caught.value, ProducerRateLimited):
        assert caught.value.retry_after == 12


async def test_the_log_holds_no_credential_token_identifier_or_words(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    app = build_app()

    async with against(app) as adapter:
        await refs(adapter)
        await adapter.fetch(ref(VIDEO))
        await people(adapter)
        app.state.tokens.clear()
        await adapter.thumbnail(VIDEO)
    with pytest.raises(ProducerAuthFailed) as refused:
        async with against(build_app(password="another")) as adapter:
            await people(adapter)

    text = caplog.text + str(refused.value)
    assert "GET /api/files/{file_uuid}/segments 200" in text
    private = (PASSWORD, "reader@example.com", "fake-access", "roof", "Budget", "Alex", VIDEO)
    assert not [word for word in private if word in text]


async def test_a_thumbnail_comes_with_its_type() -> None:
    async with against(build_app()) as adapter:
        thumbnail = await adapter.thumbnail(VIDEO)

    assert (thumbnail.content, thumbnail.content_type) == (THUMBNAIL, "image/jpeg")


async def test_a_file_without_a_picture_has_no_thumbnail() -> None:
    async with against(build_app()) as adapter:
        with pytest.raises(ProducerNotFound):
            await adapter.thumbnail(CALL)


async def test_something_that_is_not_an_image_is_not_passed_on() -> None:
    page = httpx.Response(200, content=b"<html>", headers={"Content-Type": "text/html"})

    async with reading(answering(lambda _: page)) as adapter:
        with pytest.raises(ProducerShapeError):
            await adapter.thumbnail(VIDEO)


async def test_there_is_no_player_because_opentranscribe_blocks_other_origins() -> None:
    app = build_app()
    asset = AssetLink(external_id=VIDEO, kind="video")

    async with against(app) as adapter:
        media = await adapter.media(asset, 12.0)

    assert media is None
    assert app.state.requests == []


async def test_there_is_no_live_search() -> None:
    app = build_app()

    async with against(app) as adapter:
        found = await adapter.live_search("roof", 10)

    assert found is None
    assert app.state.requests == []


@pytest.mark.parametrize(
    ("t", "path"),
    [(None, f"/files/{VIDEO}"), (0.0, f"/files/{VIDEO}?t=0"), (83.25, f"/files/{VIDEO}?t=83.25")],
)
async def test_the_link_opens_the_file_at_the_time(t: float | None, path: str) -> None:
    async with against(build_app()) as adapter:
        link = adapter.open_link(AssetLink(external_id=VIDEO, kind="video"), t)

    assert link == AppPath(app_id="opentranscribe", path=path)


async def test_one_account_is_read_and_it_is_called_reader() -> None:
    async with against(build_app()) as adapter:
        assert (adapter.key, adapter.account) == ("opentranscribe", "reader")


def test_without_a_user_name_nothing_is_read() -> None:
    assert opentranscribe.create_adapters(settings(ot_username="")) == []


def test_a_user_name_without_its_password_names_the_missing_secret() -> None:
    with pytest.raises(MissingSecretError, match="ot_password"):
        opentranscribe.create_adapters(settings(ot_password=None))
