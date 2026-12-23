"""The portal routes' wiring: sign-in, the error envelope and what is not built yet."""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import cast
from uuid import uuid4

import pytest
from argon2 import PasswordHasher
from fastapi import FastAPI
from fastapi.testclient import TestClient
from limits.aio.storage import MemoryStorage
from redis.asyncio import Redis
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from test_fusion import MemoryRedis

from opensuite import main
from opensuite.portal import routes
from opensuite.portal.auth import Session
from opensuite.portal.auth.limits import LoginLimits
from opensuite.portal.auth.sessions import RedisSessions
from opensuite.portal.auth.tool_token import HashedToolToken
from opensuite.portal.errors import PortalError
from opensuite.portal.schemas import (
    AskDelta,
    AskDone,
    AskEvent,
    AskIn,
    FacetsOut,
    SearchOut,
    SearchParams,
)
from opensuite.portal.settings import PortalSettings
from opensuite.settings import Settings

ASSET = uuid4()
BEARER = {"Authorization": "Bearer someone"}

SIGNED_IN_ROUTES = [
    ("GET", "/v1/search?q=dog", None),
    ("GET", f"/v1/assets/{ASSET}/context", None),
    ("GET", f"/v1/assets/{ASSET}/thumbnail", None),
    ("POST", "/v1/ask", {"q": "where is the dog"}),
    ("GET", "/v1/index/status", None),
    ("DELETE", "/v1/session", None),
]


class NoSessions:
    async def login(self, passphrase: str) -> Session | None:
        return None

    async def verify(self, token: str) -> bool:
        return False

    async def logout(self, token: str) -> None:
        raise AssertionError("nobody is signed in")


class NoTool:
    def verify(self, token: str) -> bool:
        return False


def app_for(config_dir: Path, **portal: object) -> FastAPI:
    return main.create_app(
        Settings(config_dir=config_dir, probe_host="probe.test", probe_interval_s=3600),
        PortalSettings.model_validate(portal),
    )


def stand_in_services(app: FastAPI) -> None:
    """Services that exist but are never reached: the request is refused before."""
    for provider in (
        routes.get_session_store,
        routes.get_tool_tokens,
        routes.get_login_limiter,
        routes.get_search_service,
        routes.get_library_service,
        routes.get_ask_service,
    ):
        app.dependency_overrides[provider] = lambda: None


@pytest.fixture
def client(config_dir: Path) -> Iterator[TestClient]:
    with TestClient(app_for(config_dir)) as http:
        yield http


@pytest.mark.parametrize(("method", "url", "body"), SIGNED_IN_ROUTES)
def test_a_part_not_built_yet_answers_not_ready(
    config_dir: Path, method: str, url: str, body: dict[str, str] | None
) -> None:
    with TestClient(app_for(config_dir, require_signin=False)) as http:
        response = http.request(method, url, json=body, headers=BEARER)

    assert response.status_code == 503
    assert response.json()["code"] == "not_ready"
    assert response.headers["retry-after"]


@pytest.mark.parametrize(("method", "url", "body"), SIGNED_IN_ROUTES)
def test_without_a_token_the_answer_is_sign_in(
    client: TestClient, method: str, url: str, body: dict[str, str] | None
) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    stand_in_services(app)
    app.dependency_overrides[routes.get_session_store] = NoSessions
    app.dependency_overrides[routes.get_tool_tokens] = NoTool

    for headers in ({}, BEARER, {"Authorization": "Basic abc"}):
        response = client.request(method, url, json=body, headers=headers)

        assert response.status_code == 401
        assert response.json()["code"] == "signin_required"


@pytest.mark.parametrize(
    ("url", "code"),
    [
        ("/v1/search", "bad_filter"),
        ("/v1/search?q=a&kind=smell", "bad_filter"),
        ("/v1/search?q=a&limit=500", "bad_filter"),
        ("/v1/search?q=a&from=2026-02-02&to=2026-01-01", "bad_filter"),
        ("/v1/assets/17/context", "bad_filter"),
    ],
)
def test_a_bad_request_answers_in_the_envelope_without_the_input(
    config_dir: Path, url: str, code: str
) -> None:
    app = app_for(config_dir, require_signin=False)
    stand_in_services(app)

    with TestClient(app) as http:
        response = http.get(url)

    assert response.status_code == 400
    assert response.json().keys() == {"code", "message"}
    assert response.json()["code"] == code
    assert "smell" not in response.text


def test_a_passphrase_that_is_too_long_is_not_echoed(client: TestClient) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    stand_in_services(app)

    response = client.post("/v1/session", json={"passphrase": "hunter2" * 100})

    assert response.status_code == 400
    assert response.json()["code"] == "bad_request"
    assert "hunter2" not in response.text


def test_home_stays_open_and_keeps_its_own_errors(client: TestClient) -> None:
    assert client.get("/healthz").status_code == 200
    assert client.get("/v1/apps").status_code == 200
    refused = client.get("/v1/apps", headers={"X-Forwarded-Host": "bad host/x"})
    assert refused.status_code == 400
    assert refused.json().keys() == {"detail"}


def test_no_cross_origin_header_is_ever_sent(client: TestClient) -> None:
    response = client.get("/v1/search?q=a", headers={"Origin": "http://evil.example"})

    assert "access-control-allow-origin" not in response.headers


def test_the_contract_lists_every_portal_route_with_typed_errors(config_dir: Path) -> None:
    paths = app_for(config_dir).openapi()["paths"]
    expected = {
        "/v1/session": {"post", "delete"},
        "/v1/search": {"get"},
        "/v1/assets/{asset}/context": {"get"},
        "/v1/assets/{asset}/thumbnail": {"get"},
        "/v1/ask": {"post"},
        "/v1/index/status": {"get"},
    }

    for path, methods in expected.items():
        assert set(paths[path]) == methods, path
        for method in methods:
            responses = paths[path][method]["responses"]
            assert "422" not in responses, path
            assert "ErrorEnvelope" in str(responses["4XX"]["content"]["application/json"]), path


def test_metrics_are_served_and_left_out_of_the_contract(client: TestClient) -> None:
    response = client.get("/metrics")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert "/metrics" not in client.get("/openapi.json").json()["paths"]


class Household(NoSessions):
    """Accepts one passphrase and remembers who was counted."""

    def __init__(self, wait: int | None = None) -> None:
        self.wait = wait
        self.clients: list[str] = []

    async def login(self, passphrase: str) -> Session | None:
        if passphrase != "open sesame":
            return None
        return Session("fresh-token", datetime(2026, 2, 1, tzinfo=UTC))

    async def hit(self, client: str) -> int | None:
        self.clients.append(client)
        return self.wait


def sign_in(config_dir: Path, household: Household, passphrase: str) -> tuple[int, str]:
    app = app_for(config_dir)
    app.dependency_overrides[routes.get_session_store] = lambda: household
    app.dependency_overrides[routes.get_login_limiter] = lambda: household
    with TestClient(app) as http:
        response = http.post(
            "/v1/session",
            json={"passphrase": passphrase},
            headers={"X-Forwarded-For": "visitor-7"},
        )
    return response.status_code, response.text


def test_the_right_passphrase_gives_a_session_counted_per_visitor(config_dir: Path) -> None:
    household = Household()

    code, text = sign_in(config_dir, household, "open sesame")

    assert code == 200
    assert "fresh-token" in text
    assert household.clients == ["visitor-7"]


@pytest.mark.parametrize(
    ("wait", "passphrase", "status", "code"),
    [(None, "guess", 401, "signin_failed"), (30, "open sesame", 429, "rate_limited")],
)
def test_a_refused_sign_in_gives_no_session(
    config_dir: Path, wait: int | None, passphrase: str, status: int, code: str
) -> None:
    got, text = sign_in(config_dir, Household(wait), passphrase)

    assert got == status
    assert code in text
    assert "fresh-token" not in text


class Searches:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.seen: list[tuple[SearchParams, str]] = []

    async def search(self, params: SearchParams, *, host: str) -> SearchOut:
        if self.error:
            raise self.error
        self.seen.append((params, host))
        nothing = FacetsOut(kind=[], app=[], year=[], speaker=[])
        return SearchOut(moments=[], facets=nothing, partial=[], next_cursor=None, index_age_s=None)


def search_with(config_dir: Path, service: Searches, url: str) -> int:
    app = app_for(config_dir, require_signin=False)
    stand_in_services(app)
    app.dependency_overrides[routes.get_search_service] = lambda: service
    with TestClient(app) as http:
        return http.get(url, headers={"X-Forwarded-Host": "nas.example.org"}).status_code


def test_the_search_service_gets_the_filters_and_the_visitor(config_dir: Path) -> None:
    service = Searches()

    status = search_with(
        config_dir,
        service,
        "/v1/search?q=dog&kind=said&kind=face&app=openaudio&from=2026-01-01&to=2026-03-01",
    )

    assert status == 200
    params, host = service.seen[0]
    assert host == "nas.example.org"
    assert params.kind == ["said", "face"]
    assert (params.app, params.date_from, params.date_to) == (
        "openaudio",
        date(2026, 1, 1),
        date(2026, 3, 1),
    )


@pytest.mark.parametrize(
    ("error", "status"),
    [(PoolTimeoutError(), 503), (PortalError(400, "cursor_invalid", "Start again."), 400)],
)
def test_a_failing_service_answers_in_the_envelope(
    config_dir: Path, error: Exception, status: int
) -> None:
    assert search_with(config_dir, Searches(error), "/v1/search?q=dog") == status


class Answers:
    def __init__(self, *, full: bool = False) -> None:
        self.full = full
        self.held = 0

    @asynccontextmanager
    async def slot(self) -> AsyncIterator[None]:
        if self.full:
            raise PortalError(429, "busy", "Two questions are being answered.", retry_after=5)
        self.held += 1
        try:
            yield
        finally:
            self.held -= 1

    async def answer(self, question: AskIn, *, host: str) -> AsyncIterator[AskEvent]:
        yield AskDelta(text=f"{question.q}: held {self.held}")
        yield AskDone(cited=[1])


def ask_with(config_dir: Path, service: Answers) -> tuple[int, dict[str, str], str]:
    app = app_for(config_dir, require_signin=False)
    stand_in_services(app)
    app.dependency_overrides[routes.get_ask_service] = lambda: service
    with TestClient(app) as http:
        response = http.post("/v1/ask", json={"q": "dog"})
    return response.status_code, dict(response.headers), response.text


def test_an_answer_streams_named_events_while_holding_its_place(config_dir: Path) -> None:
    service = Answers()

    status, headers, text = ask_with(config_dir, service)

    assert status == 200
    assert headers["content-type"].startswith("text/event-stream")
    assert 'event: delta\ndata: {"type":"delta","text":"dog: held 1"}' in text
    assert 'event: done\ndata: {"type":"done","cited":[1]}' in text
    assert service.held == 0


def test_no_free_place_is_an_answer_and_not_a_stream(config_dir: Path) -> None:
    status, headers, text = ask_with(config_dir, Answers(full=True))

    assert status == 429
    assert headers["retry-after"] == "5"
    assert '"busy"' in text


def household_settings(**values: object) -> PortalSettings:
    hasher = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
    return PortalSettings.model_validate(
        {
            "session_secret": "session-secret",
            "household_passphrase_argon2": hasher.hash("open sesame"),
            "tool_token_sha256": hashlib.sha256(b"tool-token").hexdigest(),
        }
        | values
    )


def real_sessions(redis: MemoryRedis, **values: object) -> RedisSessions:
    return RedisSessions(cast(Redis, redis), household_settings(**values))


async def test_a_session_lives_until_sign_out_and_only_its_hash_is_stored() -> None:
    redis = MemoryRedis()
    sessions = real_sessions(redis, session_max_age_s=600)

    session = await sessions.login("open sesame")

    assert session is not None
    assert len(session.token) >= 32
    assert await sessions.verify(session.token)
    [(key, kept)] = redis.values.items()
    assert session.token not in key + kept.decode()
    assert redis.expiry[key] == 600
    assert 590 < (session.expires_at - datetime.now(UTC)).total_seconds() <= 600
    await sessions.logout(session.token)
    assert not await sessions.verify(session.token)


async def test_another_token_or_passphrase_opens_nothing() -> None:
    redis = MemoryRedis()
    sessions = real_sessions(redis)

    assert await sessions.login("open says me") is None
    assert redis.values == {}
    assert not await sessions.verify("")
    assert not await sessions.verify("guess")
    assert not await sessions.verify("x" * 10_000)


@pytest.mark.parametrize(
    "missing",
    [
        {"session_secret": None},
        {"household_passphrase_argon2": None},
        {"household_passphrase_argon2": "not-a-hash"},
    ],
)
async def test_sign_in_without_its_secrets_is_not_ready(missing: dict[str, str | None]) -> None:
    with pytest.raises(PortalError) as refused:
        await real_sessions(MemoryRedis(), **missing).login("open sesame")

    assert (refused.value.status, refused.value.code) == (503, "not_ready")


@pytest.mark.parametrize(
    ("configured", "token", "accepted"),
    [(True, "tool-token", True), (True, "tool-toke", False), (False, "tool-token", False)],
)
def test_the_tool_token_is_compared_by_its_hash(
    configured: bool, token: str, accepted: bool
) -> None:
    values = {} if configured else {"tool_token_sha256": None}

    assert HashedToolToken(household_settings(**values)).verify(token) is accepted


async def test_five_tries_a_minute_for_each_visitor() -> None:
    limits = LoginLimits(MemoryStorage())

    first = [await limits.hit("one") for _ in range(5)]
    sixth = await limits.hit("one")

    assert first == [None] * 5
    assert sixth is not None
    assert 1 <= sixth <= 60
    assert await limits.hit("two") is None


async def test_thirty_tries_an_hour_for_everyone_together() -> None:
    limits = LoginLimits(MemoryStorage())

    allowed = [await limits.hit(f"visitor-{n // 5}") for n in range(30)]
    over = await limits.hit("someone-new")

    assert allowed == [None] * 30
    assert over is not None
    assert 3500 < over <= 3600


async def test_refused_tries_do_not_use_up_the_household_limit() -> None:
    limits = LoginLimits(MemoryStorage())

    for _ in range(100):
        await limits.hit("noisy")

    assert await limits.hit("quiet") is None
