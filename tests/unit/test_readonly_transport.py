"""No request that could change anything leaves the portal for a producer."""

from __future__ import annotations

import httpx
import pytest

from opensuite.portal.producers.http import ReadOnlyTransport, ReadOnlyViolation

ORIGIN = httpx.URL("http://producer.test:8080")
SIGN_IN = "/api/auth/login"


def client(sent: list[httpx.Request], post_paths: tuple[str, ...] = ()) -> httpx.AsyncClient:
    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200)

    transport = ReadOnlyTransport(
        httpx.MockTransport(answer), origin=ORIGIN, post_paths=frozenset(post_paths)
    )
    return httpx.AsyncClient(base_url=ORIGIN, transport=transport)


@pytest.mark.parametrize("method", ["GET", "HEAD", "get"])
async def test_reads_pass(method: str) -> None:
    sent: list[httpx.Request] = []

    async with client(sent) as http:
        await http.request(method, "/api/files")

    assert len(sent) == 1


@pytest.mark.parametrize(
    "method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "CONNECT", "PURGE", "post"]
)
async def test_every_other_method_is_refused_before_it_is_sent(method: str) -> None:
    sent: list[httpx.Request] = []

    async with client(sent) as http:
        with pytest.raises(ReadOnlyViolation):
            await http.request(method, "/api/files/1")

    assert sent == []


async def test_the_sign_in_post_passes_by_exact_path() -> None:
    sent: list[httpx.Request] = []

    async with client(sent, (SIGN_IN,)) as http:
        await http.post(SIGN_IN, data={"username": "reader", "password": "x"})

    assert [request.url.path for request in sent] == [SIGN_IN]


@pytest.mark.parametrize(
    "path",
    [
        f"{SIGN_IN}/",
        f"{SIGN_IN}/token",
        f"{SIGN_IN}?next=/api/files",
        "/api/auth/logout",
        "/api/auth/%6cogin",
        "/api/files",
    ],
)
async def test_no_other_post_passes_beside_the_sign_in(path: str) -> None:
    sent: list[httpx.Request] = []

    async with client(sent, (SIGN_IN,)) as http:
        with pytest.raises(ReadOnlyViolation):
            await http.post(path)

    assert sent == []


@pytest.mark.parametrize("method", ["PUT", "DELETE"])
async def test_the_sign_in_path_takes_no_other_method(method: str) -> None:
    sent: list[httpx.Request] = []

    async with client(sent, (SIGN_IN,)) as http:
        with pytest.raises(ReadOnlyViolation):
            await http.request(method, SIGN_IN)

    assert sent == []


@pytest.mark.parametrize(
    "url",
    [
        "http://elsewhere.test:8080/api/files",
        "http://producer.test:9999/api/files",
        "https://producer.test:8080/api/files",
    ],
)
async def test_a_credential_never_leaves_for_another_origin(url: str) -> None:
    sent: list[httpx.Request] = []

    async with client(sent) as http:
        with pytest.raises(ReadOnlyViolation):
            await http.get(url, headers={"Authorization": "Bearer reader-token"})

    assert sent == []
