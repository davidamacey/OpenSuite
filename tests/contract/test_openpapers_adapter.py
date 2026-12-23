"""The OpenPapers adapter against its suite feed's answers (fixtures from the OpenPapers repo)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from opensuite.portal.producers.base import ProducerAuthFailed, ProducerShapeError
from opensuite.portal.producers.models import AssetLink, AssetRef, RemovedRef
from opensuite.portal.producers.openpapers import OpenPapersAdapter, create_adapters
from opensuite.portal.producers.registry import build_adapters
from opensuite.portal.settings import PortalSettings

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures/producers/openpapers"
TOKEN = "feed-token-for-this-test"
MANUAL = "00000000-0000-7000-8000-000000000011"
LETTER = "00000000-0000-7000-8000-000000000012"
GONE = "00000000-0000-7000-8000-000000000013"
PNG = b"\x89PNG\r\n\x1a\nfirst page"


def body(name: str) -> Any:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))["body"]


def feed(**over: Callable[[httpx.Request], httpx.Response]) -> dict[str, Any]:
    """The routes of the feed; ``over`` replaces one by its path."""
    routes: dict[str, Callable[[httpx.Request], httpx.Response]] = {
        "/v1/suite/assets": lambda _: httpx.Response(
            200, json=body("assets") | {"next_cursor": None}
        ),
        f"/v1/suite/assets/{MANUAL}": lambda _: httpx.Response(200, json=body("asset")),
        f"/v1/suite/assets/{LETTER}": lambda _: httpx.Response(200, json=body("asset_email")),
        f"/v1/suite/assets/{MANUAL}/thumbnail": lambda _: httpx.Response(
            200, content=PNG, headers={"content-type": "image/png"}
        ),
        "/v1/suite/deleted": lambda _: httpx.Response(200, json=body("deleted")),
    }
    return routes | over


class Feed(httpx.AsyncBaseTransport):
    def __init__(self, routes: dict[str, Callable[[httpx.Request], httpx.Response]]) -> None:
        self.routes = routes
        self.sent: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(request)
        if request.headers.get("authorization") != f"Bearer {TOKEN}":
            return httpx.Response(401, json={"code": "unauthorized"})
        route = self.routes.get(request.url.path)
        return route(request) if route else httpx.Response(404, json={"code": "not_found"})


def adapter(transport: httpx.AsyncBaseTransport, token: str = TOKEN) -> OpenPapersAdapter:
    return OpenPapersAdapter(PortalSettings(papers_max_rps=100), token, transport=transport)


async def listing(papers: OpenPapersAdapter) -> list[Any]:
    return [entry async for entry in papers.enumerate({})]


async def test_every_shared_document_is_listed_then_every_removed_one() -> None:
    transport = Feed(feed())
    entries = await listing(adapter(transport))

    assert entries[0] == AssetRef(
        external_id=MANUAL, kind="document", fingerprint="4@2026-01-03T09:30:00+00:00"
    )
    assert entries[1:] == [RemovedRef(external_id=GONE)]
    assert [r.url.params.get("limit") for r in transport.sent] == ["200", "200"]


async def test_a_document_shared_again_is_not_removed() -> None:
    relisted = body("deleted") | {
        "items": [{"external_id": MANUAL, "updated_at": "2026-01-05T09:30:00Z"}]
    }
    entries = await listing(
        adapter(Feed(feed(**{"/v1/suite/deleted": lambda _: httpx.Response(200, json=relisted)})))
    )

    assert not [e for e in entries if isinstance(e, RemovedRef)]


async def test_a_document_keeps_each_passage_with_its_page_and_place() -> None:
    doc = await adapter(Feed(feed())).fetch(
        AssetRef(external_id=MANUAL, kind="document", fingerprint="4")
    )

    assert (doc.kind, doc.title, doc.link) == (
        "document",
        "Boiler manual",
        {"page_path": f"/d/{MANUAL}"},
    )
    assert [t.kind for t in doc.tracks] == ["text", "table", "ocr"]
    first = doc.tracks[0].items[0]
    assert (first.text, first.label, first.page, first.region) == (
        "Bleed the radiator.",
        "Boiler > Care",
        1,
        (0.1, 0.2, 0.9, 0.25),
    )
    assert doc.tracks[2].items[0].page == 2


async def test_an_email_without_a_date_is_a_document_too() -> None:
    doc = await adapter(Feed(feed())).fetch(
        AssetRef(external_id=LETTER, kind="document", fingerprint="1")
    )

    assert (doc.captured_at, [t.kind for t in doc.tracks]) == (None, ["email"])


async def test_a_place_off_the_page_is_a_shape_error() -> None:
    bad = body("asset")
    bad["tracks"][0]["items"][0]["region"] = [0.1, 0.2, 1.5, 0.25]
    papers = adapter(
        Feed(feed(**{f"/v1/suite/assets/{MANUAL}": lambda _: httpx.Response(200, json=bad)}))
    )

    with pytest.raises(ProducerShapeError):
        await papers.fetch(AssetRef(external_id=MANUAL, kind="document", fingerprint="4"))


async def test_a_refused_token_is_an_auth_failure() -> None:
    with pytest.raises(ProducerAuthFailed):
        await listing(adapter(Feed(feed()), token="wrong"))


async def test_the_thumbnail_is_the_first_page_and_must_be_a_picture() -> None:
    picture = await adapter(Feed(feed())).thumbnail(MANUAL)
    assert (picture.content, picture.content_type) == (PNG, "image/png")

    text = feed(
        **{
            f"/v1/suite/assets/{MANUAL}/thumbnail": lambda _: httpx.Response(
                200, content=b"<html>", headers={"content-type": "text/html"}
            )
        }
    )
    with pytest.raises(ProducerShapeError):
        await adapter(Feed(text)).thumbnail(MANUAL)


def test_a_document_opens_in_the_viewer_of_openpapers() -> None:
    link = adapter(Feed(feed())).open_link(AssetLink(external_id=MANUAL, kind="document"), t=None)

    assert (link.app_id, link.path) == ("openpapers", f"/d/{MANUAL}")


def test_without_the_feed_token_openpapers_is_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("opensuite.portal.settings.SECRETS_DIR", tmp_path)
    monkeypatch.delenv("OPENSUITE_PAPERS_TOKEN_FILE", raising=False)
    assert create_adapters(PortalSettings()) == []

    (tmp_path / "papers_token").write_text(f"{TOKEN}\n", encoding="utf-8")
    built = build_adapters(PortalSettings(enabled_producers=("openpapers",)))
    assert [(a.key, a.account) for a in built] == [("openpapers", "household")]
