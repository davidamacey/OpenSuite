from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import httpx
import pytest
import respx

from conftest import app_entry
from opensuite.prober import Prober, Status
from opensuite.registry import AppEntry
from opensuite.settings import Settings

PROBE_HOST = "probe.test"


def entry(app_id: str = "one", **over: object) -> AppEntry:
    return AppEntry.model_validate(app_entry(app_id, **over))


@pytest.fixture
async def clients() -> AsyncIterator[tuple[httpx.AsyncClient, httpx.AsyncClient]]:
    async with httpx.AsyncClient() as strict, httpx.AsyncClient(verify=False) as unverified:
        yield strict, unverified


def make(
    clients: tuple[httpx.AsyncClient, httpx.AsyncClient], *apps: AppEntry, **over: object
) -> Prober:
    settings = Settings.model_validate({"probe_host": PROBE_HOST} | over)
    return Prober(list(apps), settings, *clients)


@respx.mock
async def test_health_url_is_checked_instead_of_the_probe_host(
    clients: tuple[httpx.AsyncClient, httpx.AsyncClient],
) -> None:
    route = respx.get("http://app-web:8080/health").respond(200)
    app = entry(health_url="http://app-web:8080/health", health="/other", health_port=9)
    result = await make(clients, app).probe(app)
    assert result.status is Status.UP
    assert route.called


@respx.mock
@pytest.mark.parametrize(
    ("code", "expected", "status"),
    [
        (200, True, Status.UP),
        (204, True, Status.UP),
        (302, True, Status.DOWN),
        (404, True, Status.DOWN),
        (500, True, Status.DOWN),
        (502, False, Status.NOT_INSTALLED),
        (200, False, Status.UP),
    ],
)
async def test_the_answer_code_decides(
    clients: tuple[httpx.AsyncClient, httpx.AsyncClient],
    code: int,
    expected: bool,
    status: Status,
) -> None:
    respx.get(f"http://{PROBE_HOST}:1234/").respond(code)
    app = entry(expected=expected)
    result = await make(clients, app).probe(app)
    assert result.status is status
    assert result.checked_at is not None


@respx.mock
@pytest.mark.parametrize(
    "error", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow"), OSError("unreachable")]
)
async def test_no_answer_is_down(
    clients: tuple[httpx.AsyncClient, httpx.AsyncClient], error: Exception
) -> None:
    respx.get(f"http://{PROBE_HOST}:1234/").mock(side_effect=error)
    app = entry()
    assert (await make(clients, app).probe(app)).status is Status.DOWN


async def answer_after(seconds: float) -> httpx.Response:
    await asyncio.sleep(seconds)
    return httpx.Response(200)


@respx.mock
async def test_a_late_success_is_slow(
    clients: tuple[httpx.AsyncClient, httpx.AsyncClient],
) -> None:
    async def late(request: httpx.Request) -> httpx.Response:
        return await answer_after(0.1)

    respx.get(f"http://{PROBE_HOST}:1234/").mock(side_effect=late)
    app = entry()
    assert (await make(clients, app, slow_after_s=0.05).probe(app)).status is Status.SLOW


@respx.mock
async def test_the_whole_check_is_bounded_by_the_timeout(
    clients: tuple[httpx.AsyncClient, httpx.AsyncClient],
) -> None:
    async def never(request: httpx.Request) -> httpx.Response:
        return await answer_after(30)

    respx.get(f"http://{PROBE_HOST}:1234/").mock(side_effect=never)
    app = entry()
    result = await asyncio.wait_for(make(clients, app, probe_timeout_s=0.05).probe(app), timeout=5)
    assert result.status is Status.DOWN


@respx.mock
async def test_health_port_path_and_scheme_are_used(
    clients: tuple[httpx.AsyncClient, httpx.AsyncClient],
) -> None:
    route = respx.get(f"https://{PROBE_HOST}:4717/ready").respond(200)
    app = entry(scheme="https", health="/ready", health_port=4717)
    assert (await make(clients, app).probe(app)).status is Status.UP
    assert route.called


def test_an_ipv6_probe_host_is_bracketed(
    clients: tuple[httpx.AsyncClient, httpx.AsyncClient],
) -> None:
    app = entry()
    assert str(make(clients, app, probe_host="::1").health_url(app)) == "http://[::1]:1234/"


class Recording(httpx.AsyncBaseTransport):
    def __init__(self) -> None:
        self.seen: list[int | None] = []
        self.running = 0
        self.most = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request.url.port)
        self.running += 1
        self.most = max(self.most, self.running)
        await asyncio.sleep(0.01)
        self.running -= 1
        return httpx.Response(200)


async def test_only_apps_that_opt_out_skip_certificate_checks() -> None:
    strict, unverified = Recording(), Recording()
    checked = entry("checked", scheme="https", port=1)
    self_signed = entry("selfsigned", scheme="https", port=2, tls_verify=False)
    async with (
        httpx.AsyncClient(transport=strict) as a,
        httpx.AsyncClient(transport=unverified) as b,
    ):
        await make((a, b), checked, self_signed).probe_all()
    assert (strict.seen, unverified.seen) == ([1], [2])


async def test_probe_all_is_bounded_and_keeps_every_result() -> None:
    transport = Recording()
    apps = [entry(f"app{n}", port=1000 + n) for n in range(6)]
    async with httpx.AsyncClient(transport=transport) as client:
        prober = make((client, client), *apps, probe_concurrency=2)
        assert prober.result("app0").status is Status.UNKNOWN
        assert not prober.first_round_done
        await prober.probe_all()
    assert transport.most == 2
    assert [prober.result(a.id).status for a in apps] == [Status.UP] * 6
    assert prober.first_round_done
