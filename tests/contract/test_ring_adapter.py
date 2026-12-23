"""The ring detector adapter against its fake: what is indexed, linked and refused."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
from pydantic import AnyHttpUrl, ValidationError

from opensuite.portal.producers.base import (
    ProducerAuthFailed,
    ProducerError,
    ProducerNotFound,
    ProducerRateLimited,
    ProducerShapeError,
    ProducerUnavailable,
)
from opensuite.portal.producers.models import (
    AssetDoc,
    AssetLink,
    AssetRef,
    FoldedRef,
    ItemDoc,
)
from opensuite.portal.producers.registry import build_adapters
from opensuite.portal.producers.ring import RingAdapter, create_adapters
from opensuite.portal.settings import PortalSettings
from tests.fakes.ring import PICTURE, SNAPSHOT, build_app, load

TOKEN = "reader-token-for-this-test"
HOUSEKEEPER = "00000000-0000-7000-8000-000000000021"
VAN = "00000000-0000-7000-8000-000000000022"
DEER = "event:00000000-0000-7000-8000-000000000003"
CLEANING = "event:00000000-0000-7000-8000-000000000002"
QUIET = "event:00000000-0000-7000-8000-000000000001"
VAN_VISIT = "visit:00000000-0000-7000-8000-000000000012"
STAY = "visit:00000000-0000-7000-8000-000000000011"
DRIVEWAY = UUID("00000000-0000-7000-8000-000000000031")
PORCH = UUID("00000000-0000-7000-8000-000000000032")
SIDE = UUID("00000000-0000-7000-8000-000000000033")
DEER_EVENT = UUID(DEER.partition(":")[2])


@pytest.fixture(autouse=True)
def reader_token(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "ring_read_token").write_text(f"{TOKEN}\n", encoding="utf-8")
    monkeypatch.setenv("OPENSUITE_RING_READ_TOKEN_FILE", str(tmp_path / "ring_read_token"))


class Recorder(httpx.AsyncBaseTransport):
    """Keeps every request that was sent on."""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self.inner = inner
        self.sent: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(request)
        return await self.inner.handle_async_request(request)


def fake(**over: Any) -> httpx.ASGITransport:
    return httpx.ASGITransport(build_app(token=TOKEN, **over))


def settings(**over: Any) -> PortalSettings:
    values: dict[str, Any] = {"ring_max_rps": 100, "ring_place": "the cabin"}
    return PortalSettings(**values | over)


@asynccontextmanager
async def adapter(
    transport: httpx.AsyncBaseTransport | None = None, **over: Any
) -> AsyncIterator[RingAdapter]:
    built = RingAdapter(settings(**over), TOKEN, transport=transport or fake())
    try:
        yield built
    finally:
        await built.aclose()


async def listed(ring: RingAdapter) -> list[AssetRef]:
    return [found async for found in ring.enumerate({}) if isinstance(found, AssetRef)]


async def fetched(external_id: str, **over: Any) -> AssetDoc:
    async with adapter(**over) as ring:
        return await ring.fetch(AssetRef(external_id=external_id, kind="video", fingerprint=""))


def items(doc: AssetDoc, kind: str) -> list[ItemDoc]:
    return [item for track in doc.tracks if track.kind == kind for item in track.items]


def house(events: list[dict[str, Any]], visits: list[dict[str, Any]]) -> httpx.MockTransport:
    """A detector with these rows; a visit's detail is its row, without notes or clips."""

    def answer(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/events":
            return httpx.Response(200, json={"items": events, "next": None})
        if path == "/api/visits":
            return httpx.Response(200, json={"items": visits, "next": None})
        if path == "/api/system":
            return httpx.Response(200, json=load("system"))
        uuid = path.rsplit("/", 1)[1]
        row = next(v for v in visits if v["uuid"] == uuid)
        return httpx.Response(200, json=row | {"notes": "", "clips": []})

    return httpx.MockTransport(answer)


def event_row(uuid: str, **over: Any) -> dict[str, Any]:
    rows: list[dict[str, Any]] = load("events")
    row = next(e for e in rows if e["uuid"] == CLEANING.partition(":")[2])
    return row | {"uuid": uuid.partition(":")[2]} | over


def stay_row(**over: Any) -> dict[str, Any]:
    rows: list[dict[str, Any]] = load("visits")
    row = next(v for v in rows if v["uuid"] == STAY.partition(":")[2])
    return row | over


async def walked(
    transport: httpx.AsyncBaseTransport,
) -> tuple[list[str], dict[str, tuple[str, ...]]]:
    """The identifiers listed as assets, and those folded with the visits that hold them."""
    async with adapter(transport) as ring:
        found = [entry async for entry in ring.enumerate({})]
    return (
        [e.external_id for e in found if isinstance(e, AssetRef)],
        {e.external_id: e.into for e in found if isinstance(e, FoldedRef)},
    )


@pytest.mark.parametrize(
    ("over", "held"),
    [
        ({"occurred_at": "2026-12-15T15:05:00Z"}, True),  # the arrival itself
        ({"occurred_at": "2026-12-15T18:40:00Z"}, True),  # the departure itself
        ({"occurred_at": "2026-12-15T15:04:59Z"}, False),
        ({"occurred_at": "2026-12-15T18:40:01Z"}, False),
        ({"subjects": []}, False),  # nobody named: not part of anyone's visit
        ({"subjects": ["gardener"]}, False),
        ({"subjects": ["gardener", "housekeeper"]}, False),  # the gardener would be lost
    ],
)
async def test_an_event_is_part_of_a_visit_when_all_it_names_were_on_one(
    over: dict[str, Any], held: bool
) -> None:
    listed_ids, folded = await walked(house([event_row(CLEANING, **over)], [stay_row()]))

    assert folded == ({CLEANING: (STAY,)} if held else {})
    assert listed_ids == ([STAY] if held else [STAY, CLEANING])


async def test_a_visit_that_goes_on_holds_every_later_event_of_its_subject() -> None:
    later = event_row(CLEANING, occurred_at="2026-12-16T01:00:00Z")

    _, folded = await walked(house([later], [stay_row(departed_at=None)]))

    assert folded == {CLEANING: (STAY,)}


async def test_the_visit_carries_what_its_events_saw() -> None:
    first = event_row(CLEANING)
    second = event_row(
        DEER,
        occurred_at="2026-12-15T16:00:00Z",
        camera="Porch",
        labels={"person": 1, "package": 1},
        alerts=["Package"],
        summary="She takes a parcel in.",
    )
    transport = house([second, first], [stay_row()])

    async with adapter(transport) as ring:
        refs = await listed(ring)
        doc = await ring.fetch(refs[0])

    assert [r.external_id for r in refs] == [STAY]
    said = items(doc, "caption")
    assert [i.text for i in said[1:]] == [
        "housekeeper at the cabin, seen by the Driveway camera on Tuesday 15 December 2026 at "
        "10:05. A woman carries a bucket to the door.",
        "housekeeper at the cabin, seen by the Porch camera on Tuesday 15 December 2026 at "
        "11:00. She takes a parcel in.",
    ]
    assert {i.person_external_id for i in said} == {HOUSEKEEPER}
    assert [(i.label, i.person_external_id) for i in items(doc, "label")] == [
        ("housekeeper", HOUSEKEEPER),
        ("known", None),
        ("Package", None),
    ]
    assert [i.label for i in items(doc, "object")] == ["person", "car", "package"]


async def test_a_new_event_in_a_visit_indexes_the_visit_again() -> None:
    async def fingerprint(events: list[dict[str, Any]]) -> str:
        async with adapter(house(events, [stay_row()])) as ring:
            return (await listed(ring))[0].fingerprint

    one = [event_row(CLEANING)]

    assert await fingerprint(one) == await fingerprint(one)
    assert await fingerprint(one) != await fingerprint([])
    assert await fingerprint(one) != await fingerprint([event_row(CLEANING, summary="Else.")])


async def test_a_visit_without_an_arrival_clip_borrows_a_picture_from_its_clips() -> None:
    clips = [
        {"uuid": str(SIDE), "has_poster": True, "shows_subject": False},
        {"uuid": str(PORCH), "has_poster": False, "shows_subject": True},
        {"uuid": str(DEER_EVENT), "has_poster": True, "shows_subject": True},
    ]
    detail = load("visit_details")[VAN_VISIT.partition(":")[2]] | {"clips": clips}
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.path)
        if request.url.path.endswith("/poster"):
            return httpx.Response(200, content=PICTURE, headers={"Content-Type": "image/jpeg"})
        return httpx.Response(200, json=detail)

    async with adapter(httpx.MockTransport(answer)) as ring:
        await ring.thumbnail(VAN_VISIT)

    assert asked[-1] == f"/api/events/{DEER_EVENT}/poster"


async def test_visits_then_events_are_listed_across_pages() -> None:
    recorder = Recorder(fake(page_size=1))

    async with adapter(recorder) as ring:
        refs = await listed(ring)

    # CLEANING is part of STAY, so it is not an asset of its own.
    assert [(r.external_id, r.kind) for r in refs] == [
        (VAN_VISIT, "video"),
        (STAY, "video"),
        (DEER, "video"),
        (QUIET, "photo"),
    ]
    assert {r.url.params["limit"] for r in recorder.sent} == {"100"}
    assert [r.url.params.get("cursor") for r in recorder.sent] == [None, "1", None, "1", "2"]
    assert str(recorder.sent[0].url).startswith("http://ring-detector-api:8000/api/visits?")
    assert {r.headers["Authorization"] for r in recorder.sent} == {f"Bearer {TOKEN}"}


@pytest.mark.parametrize(
    ("name", "change", "external_id"),
    [
        ("events", {"summary": "Someone else."}, DEER),
        ("events", {"subjects": ["housekeeper"]}, DEER),
        ("events", {"has_clip": False}, DEER),
        ("visits", {"departed_at": "2026-12-16T04:00:00Z"}, VAN_VISIT),
        ("visits", {"subject": "gardener"}, VAN_VISIT),
        ("visits", {"notes_preview": "paid in cash"}, VAN_VISIT),
    ],
)
async def test_the_fingerprint_follows_what_is_indexed(
    name: str, change: dict[str, Any], external_id: str
) -> None:
    async def fingerprint(row: dict[str, Any]) -> str:
        def answer(request: httpx.Request) -> httpx.Response:
            wanted = request.url.path == f"/api/{name}"
            return httpx.Response(200, json={"items": [row] if wanted else [], "next": None})

        async with adapter(httpx.MockTransport(answer)) as ring:
            return (await listed(ring))[0].fingerprint

    row = load(name)[0]
    assert row["uuid"] == external_id.partition(":")[2]

    assert await fingerprint(row) == await fingerprint(dict(row))
    assert await fingerprint(row) != await fingerprint(row | change)


async def test_a_new_place_name_indexes_everything_again() -> None:
    async with adapter() as before, adapter(ring_place="the lake house") as after:
        first, second = await listed(before), await listed(after)

    assert {r.fingerprint for r in first}.isdisjoint(r.fingerprint for r in second)


async def test_a_visit_answers_who_was_where_and_when_in_one_line() -> None:
    doc = await fetched(STAY)

    assert (doc.external_id, doc.kind, doc.title) == (STAY, "video", "housekeeper at the cabin")
    assert doc.captured_at == datetime(2026, 12, 15, 15, 5, tzinfo=UTC)
    said = items(doc, "caption")
    # The house's clock (America/New_York), not UTC.
    assert said[0].text == (
        "housekeeper was at the cabin, seen by the Driveway camera: arrived Tuesday "
        "15 December 2026 at 10:05, left Tuesday 15 December 2026 at 13:40."
    )
    assert said[0].person_external_id == HOUSEKEEPER
    assert said[1].text == "Note on the visit of housekeeper at the cabin: Did the windows as well."
    assert doc.link == {}


async def test_every_sentence_of_every_asset_names_the_place() -> None:
    async with adapter() as ring:
        docs = [await ring.fetch(ref) for ref in await listed(ring)]

    assert docs
    for doc in docs:
        assert "at the cabin" in doc.title, doc.external_id
        for said in items(doc, "caption"):
            assert "at the cabin" in (said.text or ""), doc.external_id


async def test_a_visit_that_goes_on_has_no_departure() -> None:
    doc = await fetched(VAN_VISIT)

    assert items(doc, "caption")[0].text == (
        "cleaner van was at the cabin, seen by the Driveway camera: arrived Tuesday "
        "15 December 2026 at 21:30, still there when last seen Tuesday 15 December 2026 at 21:45."
    )
    assert len(items(doc, "caption")) == 1


async def test_an_event_carries_camera_place_category_names_description_and_time() -> None:
    doc = await fetched(CLEANING)

    assert (doc.kind, doc.duration_s) == ("video", 24.5)
    assert doc.title == "housekeeper at the cabin (Driveway camera)"
    assert doc.captured_at == datetime(2026, 12, 15, 15, 5, tzinfo=UTC)
    assert items(doc, "caption")[0].text == (
        "housekeeper at the cabin, seen by the Driveway camera on Tuesday 15 December 2026 at "
        "10:05. A woman carries a bucket to the door."
    )
    assert [(i.label, i.person_external_id) for i in items(doc, "label")] == [
        ("housekeeper", HOUSEKEEPER),
        ("known", None),
    ]
    assert [i.label for i in items(doc, "object")] == ["person", "car"]


async def test_an_event_without_names_says_what_was_seen() -> None:
    deer = await fetched(DEER)
    quiet = await fetched(QUIET)

    assert deer.title == "deer at the cabin (Porch camera)"
    assert [i.label for i in items(deer, "label")] == ["wildlife", "Deer"]
    assert (quiet.kind, quiet.duration_s, quiet.title) == (
        "photo",
        None,
        "motion at the cabin (Porch camera)",
    )


async def test_without_a_place_name_the_camera_is_the_place() -> None:
    doc = await fetched(STAY, ring_place="")

    assert doc.title == "housekeeper (Driveway camera)"
    assert items(doc, "caption")[0].text.startswith(
        "housekeeper was there, seen by the Driveway camera: arrived"
    )


async def test_the_house_clock_is_asked_once() -> None:
    recorder = Recorder(fake())

    async with adapter(recorder) as ring:
        for found in await listed(ring):
            await ring.fetch(found)

    assert [r.url.path for r in recorder.sent].count("/api/system") == 1


async def test_an_unknown_time_zone_is_a_shape_error() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/system":
            return httpx.Response(200, json={"timezone": "Mars/Olympus"})
        return httpx.Response(200, json=load("visit_details")[STAY.partition(":")[2]])

    async with adapter(httpx.MockTransport(answer)) as ring:
        with pytest.raises(ProducerShapeError):
            await ring.fetch(AssetRef(external_id=STAY, kind="video", fingerprint=""))


@pytest.mark.parametrize(
    "external_id",
    ["event:00000000-0000-7000-8000-000000000999", "visit:00000000-0000-7000-8000-000000000999"],
)
async def test_what_was_deleted_is_not_found(external_id: str) -> None:
    with pytest.raises(ProducerNotFound):
        await fetched(external_id)


async def test_an_unknown_kind_of_identifier_is_a_shape_error() -> None:
    with pytest.raises(ProducerShapeError):
        await fetched("camera:1")


async def test_named_people_and_vehicles_are_the_people() -> None:
    async with adapter() as ring:
        people = [(p.external_id, p.name) async for p in ring.people()]

    assert people == [(HOUSEKEEPER, "housekeeper"), (VAN, "cleaner van")]


async def test_there_is_no_live_search() -> None:
    async with adapter() as ring:
        assert await ring.live_search("housekeeper", 10) is None


@pytest.mark.parametrize("external_id", [CLEANING, STAY])
async def test_the_thumbnail_is_the_poster_of_the_event_or_of_the_arrival(external_id: str) -> None:
    recorder = Recorder(fake())

    async with adapter(recorder) as ring:
        picture = await ring.thumbnail(external_id)

    assert (picture.content, picture.content_type) == (PICTURE, "image/jpeg")
    assert recorder.sent[-1].url.path == f"/api/events/{CLEANING.partition(':')[2]}/poster"
    assert recorder.sent[-1].url.params["w"] == "720"


@pytest.mark.parametrize("external_id", [QUIET, VAN_VISIT])
async def test_there_is_no_thumbnail_without_a_stored_picture(external_id: str) -> None:
    async with adapter() as ring:
        with pytest.raises(ProducerNotFound):
            await ring.thumbnail(external_id)


@pytest.mark.parametrize(
    ("external_id", "path"),
    [
        (CLEANING, f"/events/{CLEANING.partition(':')[2]}"),
        (STAY, f"/visits/{STAY.partition(':')[2]}"),
        ("visit:../x?a=b", "/visits/..%2Fx%3Fa%3Db"),
    ],
)
async def test_the_open_link_is_the_page_in_the_web_app(external_id: str, path: str) -> None:
    async with adapter() as ring:
        link = ring.open_link(AssetLink(external_id=external_id, kind="video"), None)
        media = await ring.media(AssetLink(external_id=external_id, kind="video"), None)

    assert (link.app_id, link.path) == ("ring-detector", path)
    assert media is None, "a browser cannot send the token, so no player is offered"


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(401), ProducerAuthFailed),
        (httpx.Response(429, headers={"Retry-After": "7"}), ProducerRateLimited),
        (httpx.Response(503), ProducerUnavailable),
        (httpx.Response(200, json={"items": [{"uuid": "no subject"}]}), ProducerShapeError),
        (httpx.Response(200, text="<html>"), ProducerShapeError),
    ],
)
async def test_a_bad_answer_maps_to_one_error(
    response: httpx.Response, error: type[ProducerError]
) -> None:
    async with adapter(httpx.MockTransport(lambda _: response)) as ring:
        with pytest.raises(error):
            await listed(ring)


async def test_only_reads_of_the_known_routes_are_made() -> None:
    recorder = Recorder(fake(page_size=2))

    async with adapter(recorder) as ring:
        for found in await listed(ring):
            await ring.fetch(found)
        assert [p async for p in ring.people()]
        await ring.thumbnail(STAY)

    assert {r.method for r in recorder.sent} == {"GET"}
    assert {
        r.url.path.rsplit("/", 1)[0] + "/{id}" if "-7000-" in r.url.path else r.url.path
        for r in recorder.sent
        if not r.url.path.endswith("/poster")
    } == {
        "/api/visits",
        "/api/visits/{id}",
        "/api/events",
        "/api/events/{id}",
        "/api/subjects",
        "/api/system",
    }


async def test_logs_hold_no_token_or_content(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)

    async with adapter() as ring:
        for found in await listed(ring):
            await ring.fetch(found)
        assert [p async for p in ring.people()]

    assert "GET /api/visits/{uuid} 200" in caplog.text
    for private in (TOKEN, "housekeeper", "bucket", "windows", STAY.partition(":")[2]):
        assert private not in caplog.text


async def test_there_is_one_adapter_while_the_token_file_is_there() -> None:
    built = create_adapters(settings())

    assert [(a.key, a.account) for a in built] == [("ring-detector", "house")]
    await built[0].aclose()


async def test_without_the_token_file_the_producer_is_skipped(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.delenv("OPENSUITE_RING_READ_TOKEN_FILE")

    assert build_adapters(settings(enabled_producers="ring-detector")) == []
    assert "ring_read_token" in caplog.text


def test_the_defaults_reach_the_detector_on_the_shared_network() -> None:
    made = PortalSettings()

    assert made.ring_url == AnyHttpUrl("http://ring-detector-api:8000")
    assert made.ring_place == ""
    assert "ring-detector" in made.enabled_producers
    with pytest.raises(ValidationError):
        PortalSettings(ring_url="file:///etc/passwd")


async def test_each_camera_comes_with_its_newest_picture_by_one_read() -> None:
    recorder = Recorder(fake())

    async with adapter(recorder) as ring:
        cameras = await ring.cameras()

    assert [(c.id, c.name, c.picture_at, c.picture_event) for c in cameras] == [
        (DRIVEWAY, "Driveway", datetime(2026, 12, 15, 18, 50, tzinfo=UTC), None),
        (PORCH, "Porch", datetime(2026, 12, 15, 18, 40, tzinfo=UTC), DEER_EVENT),
        (SIDE, "Side", None, None),
    ]
    assert [(r.method, r.url.path) for r in recorder.sent] == [("GET", "/api/overview")]


async def test_a_picture_is_the_live_snapshot_or_a_clips_whole_poster() -> None:
    recorder = Recorder(fake())

    async with adapter(recorder) as ring:
        live = await ring.camera_picture(DRIVEWAY, None)
        clip = await ring.camera_picture(PORCH, DEER_EVENT)

    assert (live.content, clip.content) == (SNAPSHOT, PICTURE)
    assert [(r.method, r.url.path, r.url.query) for r in recorder.sent] == [
        ("GET", f"/api/cameras/{DRIVEWAY}/snapshot", b""),
        ("GET", f"/api/events/{DEER_EVENT}/poster", b""),
    ]


async def test_a_camera_without_a_picture_says_so() -> None:
    async with adapter() as ring:
        with pytest.raises(ProducerNotFound):
            await ring.camera_picture(SIDE, None)
