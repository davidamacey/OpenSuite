"""Cameras now: when it is shown, what it lists and how a picture is passed on."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from test_fusion import FakeAdapter, MemoryReader, asset, candidate, search_service, settings
from test_portal_routes import app_for

from opensuite.portal import routes
from opensuite.portal.ask.recency import shows_cameras
from opensuite.portal.cameras import Cameras
from opensuite.portal.errors import PortalError
from opensuite.portal.producers.base import ProducerNotFound, ProducerUnavailable
from opensuite.portal.producers.models import CameraDoc, ProducerKey, Thumbnail

PORCH = UUID(int=32)
CLIP = UUID(int=3)
SEEN = datetime(2026, 12, 15, 18, 40, tzinfo=UTC)


class FakeCameras(FakeAdapter):
    """The ring detector's camera reads."""

    def __init__(self, *, error: Exception | None = None) -> None:
        super().__init__("ring-detector", account="house")
        self.broken = error
        self.pictured_of: list[tuple[UUID, UUID | None]] = []

    async def cameras(self) -> list[CameraDoc]:
        self.asked.append("cameras")
        if self.broken:
            raise self.broken
        return [
            CameraDoc(id=PORCH, name="Porch", picture_at=SEEN, picture_event=CLIP),
            CameraDoc(id=UUID(int=31), name="Driveway", picture_at=SEEN),
            CameraDoc(id=UUID(int=33), name="Side"),
        ]

    async def camera_picture(self, camera: UUID, event: UUID | None) -> Thumbnail:
        if self.broken:
            raise self.broken
        self.pictured_of.append((camera, event))
        return Thumbnail(content=b"jpeg", content_type="image/jpeg")


def a_clip() -> MemoryReader:
    reader = MemoryReader()
    reader.recent = [candidate(1, asset(7, producer="ring-detector", kind="video"), None)]
    return reader


def service(reader: MemoryReader, *adapters: FakeAdapter) -> Cameras:
    values: dict[str, object] = {"ring_place": "the cabin"}
    return Cameras(search_service(reader, *adapters, **values), settings(**values))


@pytest.mark.parametrize(
    ("q", "app", "shown"),
    [
        ("latest at the cabin", None, True),
        ("any pictures of the van", None, True),
        ("is the camera working", "ring-detector", True),
        ("photo of the porch", None, True),
        ("a snapshot please", None, True),
        ("who is there now", None, True),
        ("who boiled the kettle", None, False),
        ("snow on the roof", None, False),
        ("latest picture", "opentranscribe", False),
    ],
)
def test_the_cameras_are_shown_for_questions_about_them_or_the_latest(
    q: str, app: ProducerKey | None, shown: bool
) -> None:
    assert shows_cameras(q, app) is shown


async def test_the_cameras_and_the_five_newest_events() -> None:
    reader = a_clip()

    out = await service(reader, FakeCameras()).overview("latest", None, host="nas.test")

    porch, driveway, side = out.cameras
    assert (porch.name, porch.place, porch.picture_at) == ("Porch", "the cabin", SEEN)
    assert porch.picture == f"/v1/cameras/{PORCH}/picture?event={CLIP}"
    assert driveway.picture == f"/v1/cameras/{UUID(int=31)}/picture"
    assert (side.picture, side.picture_at) == (None, None)
    assert [m.asset.id.int for m in out.events] == [7]
    assert reader.recent_of == ("ring-detector", 5, "event:")
    assert out.partial == []


async def test_another_question_asks_nothing_of_the_detector() -> None:
    cameras, reader = FakeCameras(), a_clip()

    out = await service(reader, cameras).overview("who boiled the kettle", None, host="nas.test")

    assert (out.cameras, out.events, out.partial) == ([], [], [])
    assert cameras.asked == []
    assert reader.recent_of is None


async def test_a_detector_that_does_not_answer_leaves_the_indexed_events() -> None:
    cameras = FakeCameras(error=ProducerUnavailable("down"))

    out = await service(a_clip(), cameras).overview("latest", None, host="nas.test")

    assert (out.cameras, out.partial) == ([], ["ring-detector"])
    assert len(out.events) == 1


async def test_a_picture_is_passed_on() -> None:
    cameras = FakeCameras()

    picture = await service(MemoryReader(), cameras).picture(PORCH, CLIP)

    assert picture.content == b"jpeg"
    assert cameras.pictured_of == [(PORCH, CLIP)]


@pytest.mark.parametrize(
    ("adapters", "status", "code"),
    [
        ((), 404, "not_found"),
        ((FakeCameras(error=ProducerNotFound("none")),), 404, "not_found"),
        ((FakeCameras(error=ProducerUnavailable("down")),), 503, "index_unavailable"),
    ],
)
async def test_a_picture_that_cannot_be_had_is_refused(
    adapters: tuple[FakeCameras, ...], status: int, code: str
) -> None:
    with pytest.raises(PortalError) as refused:
        await service(MemoryReader(), *adapters).picture(PORCH, None)

    assert (refused.value.status, refused.value.code) == (status, code)


def test_the_picture_route_serves_it_briefly_cached_or_refuses_in_the_envelope(
    config_dir: Path,
) -> None:
    app = app_for(config_dir, require_signin=False)
    served = service(MemoryReader(), FakeCameras())
    app.dependency_overrides[routes.get_camera_service] = lambda: served

    with TestClient(app) as http:
        picture = http.get(f"/v1/cameras/{PORCH}/picture?event={CLIP}")
        app.dependency_overrides[routes.get_camera_service] = lambda: service(MemoryReader())
        missing = http.get(f"/v1/cameras/{PORCH}/picture")

    assert (picture.status_code, picture.content) == (200, b"jpeg")
    assert picture.headers["content-type"] == "image/jpeg"
    assert picture.headers["cache-control"] == "private, max-age=30"
    assert picture.headers["x-content-type-options"] == "nosniff"
    assert missing.status_code == 404
    assert missing.json().keys() == {"code", "message"}
