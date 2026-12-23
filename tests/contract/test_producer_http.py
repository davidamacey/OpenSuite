"""How the producer HTTP client maps answers, bounds bodies and logs requests."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

import httpx
import pytest
from pydantic import BaseModel

from opensuite.portal.producers.base import (
    ProducerAuthFailed,
    ProducerError,
    ProducerNotFound,
    ProducerRateLimited,
    ProducerShapeError,
    ProducerUnavailable,
)
from opensuite.portal.producers.http import Bounds, ProducerHttp, ReadOnlyViolation

Handler = Callable[[httpx.Request], httpx.Response]


class Recording(BaseModel):
    name: str


@asynccontextmanager
async def producer(handler: Handler, *, max_bytes: int = 1000) -> AsyncIterator[ProducerHttp]:
    http = ProducerHttp(
        "http://producer.test:5474",
        Bounds(timeout_s=5, max_rps=1000, max_response_bytes=max_bytes),
        post_paths=("/api/auth/login",),
        transport=httpx.MockTransport(handler),
    )
    try:
        yield http
    finally:
        await http.aclose()


async def test_an_answer_is_validated_into_its_model() -> None:
    seen: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json={"name": "kitchen", "extra": 1})

    async with producer(answer) as http:
        got = await http.get("/api/v1/recordings/{id}", Recording, path={"id": "a b/c"})

    assert got == Recording(name="kitchen")
    assert seen == ["http://producer.test:5474/api/v1/recordings/a%20b%2Fc"]


@pytest.mark.parametrize("identifier", [".", "..", ""])
async def test_an_identifier_cannot_walk_the_path(identifier: str) -> None:
    async with producer(lambda _: httpx.Response(200, json={"name": "x"})) as http:
        with pytest.raises(ProducerShapeError):
            await http.get("/api/files/{id}/segments", Recording, path={"id": identifier})


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (401, ProducerAuthFailed),
        (403, ProducerAuthFailed),
        (404, ProducerNotFound),
        (500, ProducerUnavailable),
        (503, ProducerUnavailable),
        (302, ProducerShapeError),
        (422, ProducerShapeError),
    ],
)
async def test_a_status_maps_to_one_error(status: int, error: type[ProducerError]) -> None:
    async with producer(lambda _: httpx.Response(status)) as http:
        with pytest.raises(error):
            await http.get("/api/files", Recording)


@pytest.mark.parametrize(
    ("header", "seconds"), [("17", 17.0), ("soon", 60.0), (None, 60.0), ("-5", 0.0)]
)
async def test_a_rate_limit_carries_the_wait(header: str | None, seconds: float) -> None:
    headers = {} if header is None else {"Retry-After": header}

    async with producer(lambda _: httpx.Response(429, headers=headers)) as http:
        with pytest.raises(ProducerRateLimited) as caught:
            await http.get("/api/files", Recording)

    assert caught.value.retry_after == seconds


async def test_a_producer_that_cannot_be_reached_is_unavailable() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    async with producer(refuse) as http:
        with pytest.raises(ProducerUnavailable):
            await http.get("/api/files", Recording)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, content=b"not json"),
        httpx.Response(200, json={"name": ["private transcript words"]}),
    ],
)
async def test_a_bad_shape_is_reported_without_the_content(response: httpx.Response) -> None:
    async with producer(lambda _: response) as http:
        with pytest.raises(ProducerShapeError) as caught:
            await http.get("/api/files", Recording)

    assert "private transcript words" not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__


@pytest.mark.parametrize("declared", [True, False])
async def test_a_body_over_the_limit_is_cut_off(declared: bool) -> None:
    async def chunks() -> AsyncIterator[bytes]:
        for _ in range(10):
            yield b"x" * 50

    content = b"x" * 500 if declared else chunks()

    async with producer(lambda _: httpx.Response(200, content=content), max_bytes=100) as http:
        with pytest.raises(ProducerShapeError, match="too large"):
            await http.get_bytes("/api/files")


async def test_bytes_come_with_their_type() -> None:
    def answer(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"img", headers={"Content-Type": "image/webp; q=1"})

    async with producer(answer) as http:
        assert await http.get_bytes("/thumb") == (b"img", "image/webp")


async def test_the_sign_in_posts_a_form_and_no_other_path_can() -> None:
    bodies: list[bytes] = []

    def answer(request: httpx.Request) -> httpx.Response:
        bodies.append(request.content)
        return httpx.Response(200, json={"name": "token"})

    async with producer(answer) as http:
        await http.post_form("/api/auth/login", {"username": "reader"}, Recording)
        with pytest.raises(ReadOnlyViolation):
            await http.post_form("/api/files", {"username": "reader"}, Recording)

    assert bodies == [b"username=reader"]


async def test_the_log_has_the_template_and_no_query_header_or_identifier(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="opensuite")
    caplog.set_level(logging.INFO)

    async with producer(lambda _: httpx.Response(200, json={"name": "x"})) as http:
        await http.get(
            "/api/files/{id}",
            Recording,
            path={"id": "f1le-identifier"},
            params={"q": "secret words"},
            headers={"Authorization": "Bearer reader-token"},
        )

    text = caplog.text
    assert "GET /api/files/{id} 200" in text
    assert not any(word in text for word in ("secret", "reader-token", "f1le-identifier"))
