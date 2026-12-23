"""The OpenProcessor adapter against its fake: one library per key, only what that key reads."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from datetime import UTC, datetime

import httpx
import pytest
from pydantic import AnyHttpUrl, SecretStr

from opensuite.portal.producers.base import (
    ProducerAuthFailed,
    ProducerError,
    ProducerNotFound,
    ProducerRateLimited,
    ProducerShapeError,
    ProducerUnavailable,
)
from opensuite.portal.producers.models import (
    THUMBNAIL_MAX_BYTES,
    AssetDoc,
    AssetLink,
    AssetRef,
    GroupRef,
    ItemDoc,
    LiveHit,
)
from opensuite.portal.producers.openprocessor import OpenProcessorAdapter, create_adapters
from opensuite.portal.settings import OpLibrary, PortalSettings
from tests.fakes.openprocessor import JPEG, build_app, load

BEACH, RECEIPT = f"{0xA1:032x}", f"{0xA2:032x}"
PARTY, SCAN = f"{0xB1:032x}", f"{0xC1:032x}"
ANA = "00000000-0000-7000-8000-000000000031"
RUI = "00000000-0000-7000-8000-000000000032"
KEY = "op_abcd1234_" + "0f" * 32
Handler = Callable[[httpx.Request], httpx.Response]


class Recorder(httpx.AsyncBaseTransport):
    """Keeps every request that was sent on."""

    def __init__(self, inner: httpx.AsyncBaseTransport | None = None) -> None:
        self.inner = inner or httpx.ASGITransport(build_app(key=KEY, page_size=2))
        self.sent: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(request)
        return await self.inner.handle_async_request(request)


def library(slug: str = "family", key: str | None = KEY) -> OpLibrary:
    secret = SecretStr(key) if key else None
    return OpLibrary(slug=slug, secret_name=f"op_key_{slug}", key=secret)


def settings(*libraries: OpLibrary) -> PortalSettings:
    return PortalSettings(
        op_url=AnyHttpUrl("http://openprocessor.test:4603"),
        op_max_rps=100,
        op_libraries=libraries or (library(),),
    )


@asynccontextmanager
async def adapter(
    transport: httpx.AsyncBaseTransport | None = None,
) -> AsyncIterator[OpenProcessorAdapter]:
    built = OpenProcessorAdapter(settings(), library(), transport=transport or Recorder())
    try:
        yield built
    finally:
        await built.aclose()


def answering(handler: Handler) -> httpx.MockTransport:
    return httpx.MockTransport(handler)


async def listed(
    op: OpenProcessorAdapter, known: Mapping[str, int] | None = None
) -> list[AssetRef | GroupRef]:
    return [found async for found in op.enumerate(known or {})]


async def fetched(external_id: str, kind: str = "photo") -> AssetDoc:
    async with adapter() as op:
        return await op.fetch(
            AssetRef.model_validate({"external_id": external_id, "kind": kind, "fingerprint": ""})
        )


def items(doc: AssetDoc, kind: str) -> list[ItemDoc]:
    return [item for track in doc.tracks if track.kind == kind for item in track.items]


async def test_every_photo_and_video_is_listed_by_bucket_across_pages() -> None:
    recorder = Recorder()

    async with adapter(recorder) as op:
        found = await listed(op)

    assert [f for f in found if isinstance(f, GroupRef)] == [
        GroupRef(name="2026-06", count=3),
        GroupRef(name="undated", count=1),
    ]
    refs = [f for f in found if isinstance(f, AssetRef)]
    assert [(r.external_id, r.kind, r.group) for r in refs] == [
        (BEACH, "photo", "2026-06"),
        (RECEIPT, "photo", "2026-06"),
        (PARTY, "video", "2026-06"),
        (SCAN, "photo", "undated"),
    ]
    assert len({r.fingerprint for r in refs}) == 4
    pages = [r.url.params for r in recorder.sent if r.url.path.endswith("/timeline/photos")]
    assert [(p["bucket"], p.get("cursor"), p["order"], p["limit"]) for p in pages] == [
        ("2026-06", None, "added", "200"),
        ("2026-06", "2", "added", "200"),
        ("undated", None, "added", "200"),
    ]


async def test_near_copies_stacked_in_the_app_are_listed_too() -> None:
    recorder = Recorder()

    async with adapter(recorder) as op:
        await listed(op)

    assert [r.url.params["collapse_stacks"] for r in recorder.sent] == ["false"] * 4


async def test_a_bucket_with_the_known_count_is_not_listed_again() -> None:
    recorder = Recorder()

    async with adapter(recorder) as op:
        found = await listed(op, {"2026-06": 3, "undated": 2})

    assert [(f.name, f.skipped) for f in found if isinstance(f, GroupRef)] == [
        ("2026-06", True),
        ("undated", False),
    ]
    assert [f.external_id for f in found if isinstance(f, AssetRef)] == [SCAN]
    assert "2026-06" not in [r.url.params.get("bucket") for r in recorder.sent]


async def test_a_photo_is_fetched_from_its_id_and_kind_alone() -> None:
    doc = await fetched(BEACH)

    assert (doc.external_id, doc.kind, doc.title) == (BEACH, "photo", "Beach day")
    assert doc.captured_at == datetime(2026, 6, 14, 17, 22, 5, tzinfo=UTC)
    assert (doc.duration_s, doc.link) == (None, {"slug": "family"})
    assert sorted(track.kind for track in doc.tracks) == [
        "caption",
        "face",
        "label",
        "object",
        "ocr",
    ]
    assert [i.text for i in items(doc, "caption")] == ["The kids building a sandcastle."]
    assert [i.text for i in items(doc, "ocr")] == ["LIFEGUARD ON DUTY"]
    assert [i.label for i in items(doc, "label")] == ["Travel/Portugal", "Beach"]
    assert [i.label for i in items(doc, "object")] == ["Dog", "Sports ball"]
    assert {i.start_s for track in doc.tracks for i in track.items} == {None}


async def test_each_named_person_of_a_photo_is_one_face_item() -> None:
    faces = items(await fetched(BEACH), "face")

    assert [(f.label, f.person_external_id) for f in faces] == [("Ana", ANA)]


async def test_a_photo_without_title_or_offset_uses_its_file_name_and_wall_clock() -> None:
    doc = await fetched(RECEIPT)

    assert doc.title == "receipt.jpg"
    assert doc.captured_at == datetime(2026, 6, 2, 9, 0, tzinfo=UTC)
    assert [track.kind for track in doc.tracks] == ["ocr"]


async def test_an_undated_photo_with_nothing_read_is_only_its_title() -> None:
    doc = await fetched(SCAN)

    assert (doc.title, doc.captured_at, doc.tracks) == ("scan001.jpg", None, ())


async def test_a_video_has_its_objects_and_people_with_their_times() -> None:
    doc = await fetched(PARTY, "video")

    assert (doc.kind, doc.duration_s) == ("video", 95.5)
    assert [(i.label, i.start_s, i.end_s) for i in items(doc, "object")] == [
        ("birthday cake", 3.0, 9.0),
        ("birthday cake", 40.0, 44.0),
    ]
    assert [(i.label, i.person_external_id, i.start_s, i.end_s) for i in items(doc, "face")] == [
        ("Rui", RUI, 12.0, 20.0)
    ]
    assert [i.text for i in items(doc, "caption")] == ["A birthday party."]


async def test_a_photo_that_left_the_library_is_not_found() -> None:
    with pytest.raises(ProducerNotFound):
        await fetched("f" * 32)


async def test_named_people_are_listed_across_pages() -> None:
    recorder = Recorder(httpx.ASGITransport(build_app(page_size=1)))

    async with adapter(recorder) as op:
        people = [(p.external_id, p.name) async for p in op.people()]

    assert people == [(ANA, "Ana"), (RUI, "Rui")]
    assert [r.url.params["named"] for r in recorder.sent] == ["true", "true"]


async def test_a_library_with_face_recognition_off_has_no_people() -> None:
    async with adapter(httpx.ASGITransport(build_app(faces_off=True))) as op:
        assert [p async for p in op.people()] == []


async def test_any_other_refusal_of_the_people_list_is_an_error() -> None:
    async with adapter(answering(lambda _: httpx.Response(422))) as op:
        with pytest.raises(ProducerShapeError):
            _ = [p async for p in op.people()]


async def test_live_search_keeps_the_apps_order_and_moments() -> None:
    recorder = Recorder()

    async with adapter(recorder) as op:
        hits = await op.live_search("birthday cake", 900)

    assert hits == [
        LiveHit(external_id=PARTY, start_s=40.0, end_s=42.0, score=0.41),
        LiveHit(external_id=BEACH, score=0.38),
    ]
    assert dict(recorder.sent[0].url.params) == {"q": "birthday cake", "limit": "200"}


async def test_a_thumbnail_is_the_mid_size_picture() -> None:
    recorder = Recorder()

    async with adapter(recorder) as op:
        picture = await op.thumbnail(BEACH)

    assert (picture.content, picture.content_type) == (JPEG, "image/jpeg")
    assert recorder.sent[0].url.path == f"/curation/projects/family/images/{BEACH}/thumbnail"
    assert recorder.sent[0].url.params["size"] == "720"


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(404), ProducerNotFound),
        (httpx.Response(503), ProducerUnavailable),
        (httpx.Response(200, content=b"<svg/>", headers={"Content-Type": "image/svg+xml"}),
         ProducerShapeError),
        (httpx.Response(200, content=b"", headers={"Content-Type": "image/jpeg"}),
         ProducerShapeError),
        (httpx.Response(200, content=b"x" * (THUMBNAIL_MAX_BYTES + 1),
                        headers={"Content-Type": "image/jpeg"}), ProducerShapeError),
    ],
)  # fmt: skip
async def test_only_a_small_image_is_a_thumbnail(
    response: httpx.Response, error: type[ProducerError]
) -> None:
    async with adapter(answering(lambda _: response)) as op:
        with pytest.raises(error):
            await op.thumbnail(BEACH)


async def test_nothing_plays_in_the_browser_without_the_key() -> None:
    async with adapter() as op:
        assert await op.media(AssetLink(external_id=PARTY, kind="video"), 3.0) is None


@pytest.mark.parametrize(
    ("kind", "link", "t", "path"),
    [
        ("video", {"slug": "family"}, 41.0, f"/p/family/library/photo/{PARTY}?t=41"),
        ("video", {"slug": "family"}, None, f"/p/family/library/photo/{PARTY}"),
        ("photo", {"slug": "family"}, 0.0, f"/p/family/library/photo/{PARTY}"),
        ("photo", {"slug": "holidays"}, None, f"/p/holidays/library/photo/{PARTY}"),
        ("photo", {}, None, f"/p/family/library/photo/{PARTY}"),
    ],
)
async def test_the_open_link_goes_to_the_library_it_came_from(
    kind: str, link: dict[str, str], t: float | None, path: str
) -> None:
    asset = AssetLink.model_validate({"external_id": PARTY, "kind": kind, "link": link})

    async with adapter() as op:
        opened = op.open_link(asset, t)

    assert (opened.app_id, opened.path) == ("openprocessor", path)


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(401), ProducerAuthFailed),
        # A key without library.read, which every OpenProcessor service key is.
        (httpx.Response(403), ProducerAuthFailed),
        (httpx.Response(429, headers={"Retry-After": "7"}), ProducerRateLimited),
        (httpx.Response(503), ProducerUnavailable),
        (httpx.Response(200, json={"buckets": [{"key": "2026-06"}]}), ProducerShapeError),
    ],
)
async def test_a_bad_answer_maps_to_one_error(
    response: httpx.Response, error: type[ProducerError]
) -> None:
    async with adapter(answering(lambda _: response)) as op:
        with pytest.raises(error):
            await listed(op)


async def test_an_impossible_span_is_a_shape_error_that_quotes_nothing() -> None:
    video = load("videos")[PARTY]
    video["objects"][0]["spans"] = [{"start_s": 9.0, "end_s": 1.0}]
    detail = load("photos")[PARTY]

    def answer(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/people"):
            return httpx.Response(200, json={"people": []})
        return httpx.Response(200, json=video if "/videos/" in path else detail)

    async with adapter(answering(answer)) as op:
        with pytest.raises(ProducerShapeError) as raised:
            await op.fetch(AssetRef(external_id=PARTY, kind="video", fingerprint=""))

    assert "birthday" not in str(raised.value)
    assert raised.value.__suppress_context__


async def test_there_is_one_adapter_per_library_that_has_a_key(
    caplog: pytest.LogCaptureFixture,
) -> None:
    other = "op_zzzz9999_" + "ab" * 32

    built = create_adapters(
        settings(library(), library("grandma", None), library("holidays", other))
    )

    assert [(a.key, a.account) for a in built] == [
        ("openprocessor", "family"),
        ("openprocessor", "holidays"),
    ]
    assert "grandma" in caplog.text
    assert "op_key_grandma" in caplog.text
    assert other not in caplog.text
    for each in built:
        await each.aclose()


async def test_no_library_means_no_adapter() -> None:
    assert create_adapters(PortalSettings(op_libraries=())) == []


async def test_a_library_is_read_with_its_own_key() -> None:
    other = "op_zzzz9999_" + "ab" * 32
    recorder = Recorder(httpx.ASGITransport(build_app(slug="holidays", key=other)))
    op = OpenProcessorAdapter(
        settings(library(), library("holidays", other)),
        library("holidays", other),
        transport=recorder,
    )

    await listed(op)
    await op.aclose()

    assert {r.headers["Authorization"] for r in recorder.sent} == {f"Bearer {other}"}
    assert {r.url.path.split("/")[3] for r in recorder.sent} == {"holidays"}


async def test_only_reads_of_the_library_routes_are_made() -> None:
    recorder = Recorder()

    async with adapter(recorder) as op:
        for found in await listed(op):
            if isinstance(found, AssetRef):
                await op.fetch(found)
        assert [p async for p in op.people()]
        await op.live_search("cake", 5)
        await op.thumbnail(BEACH)

    prefix = "/curation/projects/family/"
    ids = (BEACH, RECEIPT, PARTY, SCAN)
    seen = set()
    for request in recorder.sent:
        path = request.url.path.removeprefix(prefix)
        for image_id in ids:
            path = path.replace(image_id, "{id}")
        seen.add((request.method, path))
    assert seen == {
        ("GET", "library/timeline/buckets"),
        ("GET", "library/timeline/photos"),
        ("GET", "library/photos/{id}"),
        ("GET", "library/videos/{id}"),
        ("GET", "library/videos/{id}/people"),
        ("GET", "library/people"),
        ("GET", "library/search"),
        ("GET", "images/{id}/thumbnail"),
    }


async def test_logs_hold_no_key_query_or_content(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)

    async with adapter() as op:
        for found in await listed(op):
            if isinstance(found, AssetRef):
                await op.fetch(found)
        assert [p async for p in op.people()]
        await op.live_search("where is the secret cake", 5)
        await op.thumbnail(BEACH)

    assert "GET /curation/projects/{project}/library/photos/{image_id} 200" in caplog.text
    for private in (KEY, "0f0f0f", "secret cake", "sandcastle", "LIFEGUARD", "Ana", BEACH):
        assert private not in caplog.text
