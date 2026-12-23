"""The only way out to a producer: a client that cannot write.

Reads are GET and HEAD to the producer's own origin. The one POST that exists is a sign-in, and it
must be named by its exact path. Bodies are bounded, requests are paced, and the log holds the
method, the path template, the status and the time, never headers, queries or bodies.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import httpx
from aiolimiter import AsyncLimiter
from pydantic import BaseModel, ValidationError

from .base import (
    ProducerAuthFailed,
    ProducerNotFound,
    ProducerRateLimited,
    ProducerShapeError,
    ProducerUnavailable,
)

log = logging.getLogger(__name__)
# httpx logs every request URL, query included, at INFO.
logging.getLogger("httpx").setLevel(logging.WARNING)

CONNECT_TIMEOUT_S = 3.0
MAX_CONNECTIONS = 4
DEFAULT_RETRY_AFTER_S = 60.0
_READS = frozenset({"GET", "HEAD"})

Params = Mapping[str, str | int | float | bool]


class ReadOnlyViolation(RuntimeError):
    """A request that could write or leave the producer's origin: a programming error."""


class ReadOnlyTransport(httpx.AsyncBaseTransport):
    """Refuses, before anything is sent, every request that is not a read."""

    def __init__(
        self,
        inner: httpx.AsyncBaseTransport,
        *,
        origin: httpx.URL,
        post_paths: frozenset[str] = frozenset(),
    ) -> None:
        self._inner = inner
        self._origin = (origin.scheme, origin.host, origin.port)
        # Compared with the raw path, which carries the query: no query, no encoded spelling.
        self._post_paths = frozenset(path.encode("ascii") for path in post_paths)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        """Send a read; raise for anything else."""
        url = request.url
        if (url.scheme, url.host, url.port) != self._origin:
            raise ReadOnlyViolation("a request to another origin was refused")
        if request.method not in _READS and not (
            request.method == "POST" and url.raw_path in self._post_paths
        ):
            raise ReadOnlyViolation(f"{request.method} was refused: producers are only read")
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        """Close the wrapped transport."""
        await self._inner.aclose()


def _retry_after(header: str | None) -> float:
    if header is None:
        return DEFAULT_RETRY_AFTER_S
    try:
        return max(0.0, float(header))
    except ValueError:
        try:
            return max(0.0, parsedate_to_datetime(header).timestamp() - time.time())
        except (TypeError, ValueError):
            return DEFAULT_RETRY_AFTER_S


def _check_status(response: httpx.Response) -> None:
    status = response.status_code
    if response.is_success:
        return
    if status == httpx.codes.TOO_MANY_REQUESTS:
        raise ProducerRateLimited(_retry_after(response.headers.get("Retry-After")))
    if status in (httpx.codes.UNAUTHORIZED, httpx.codes.FORBIDDEN):
        raise ProducerAuthFailed(f"status {status}")
    if status == httpx.codes.NOT_FOUND:
        raise ProducerNotFound(f"status {status}")
    if response.is_server_error:
        raise ProducerUnavailable(f"status {status}")
    raise ProducerShapeError(f"status {status}")


def _fill(template: str, values: Mapping[str, str]) -> str:
    """Put identifiers into a path template; none of them can change the path's shape."""
    if any(value in ("", ".", "..") for value in values.values()):
        raise ProducerShapeError(f"unusable identifier for {template}")
    return template.format_map({key: quote(value, safe="") for key, value in values.items()})


@dataclass(frozen=True)
class Bounds:
    """The limits of one producer's requests."""

    timeout_s: float
    max_rps: float
    max_response_bytes: int


class ProducerHttp:
    """One producer account's client. Use one per event loop and close it.

    Templates are logged as written (without any query), so identifiers go in ``path``, never in
    the template.
    """

    def __init__(
        self,
        base_url: str,
        bounds: Bounds,
        *,
        headers: Mapping[str, str] | None = None,
        post_paths: Iterable[str] = (),
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        origin = httpx.URL(base_url)
        inner = transport or httpx.AsyncHTTPTransport(
            limits=httpx.Limits(max_connections=MAX_CONNECTIONS), trust_env=False
        )
        self._client = httpx.AsyncClient(
            base_url=origin,
            headers=dict(headers or {}),
            timeout=httpx.Timeout(bounds.timeout_s, connect=CONNECT_TIMEOUT_S),
            follow_redirects=False,
            trust_env=False,
            transport=ReadOnlyTransport(inner, origin=origin, post_paths=frozenset(post_paths)),
        )
        self._deadline_s = CONNECT_TIMEOUT_S + bounds.timeout_s
        self._max_bytes = bounds.max_response_bytes
        self._pace = AsyncLimiter(1, 1 / bounds.max_rps)

    async def get[M: BaseModel](
        self,
        template: str,
        model: type[M],
        *,
        path: Mapping[str, str] | None = None,
        params: Params | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> M:
        """GET ``template`` filled with ``path`` and validate the JSON answer into ``model``."""
        request = self._request("GET", template, path, params=params, headers=headers)
        body, _ = await self._send(request, template)
        return self._parse(template, body, model)

    async def get_bytes(
        self,
        template: str,
        *,
        path: Mapping[str, str] | None = None,
        params: Params | None = None,
        headers: Mapping[str, str] | None = None,
        max_bytes: int | None = None,
    ) -> tuple[bytes, str]:
        """GET a body and its media type, at most ``max_bytes`` long."""
        request = self._request("GET", template, path, params=params, headers=headers)
        return await self._send(request, template, max_bytes)

    async def post_form[M: BaseModel](
        self, sign_in_path: str, form: Mapping[str, str], model: type[M]
    ) -> M:
        """The sign-in: a form POST to a path that was named when the client was built."""
        request = self._client.build_request("POST", sign_in_path, data=dict(form))
        body, _ = await self._send(request, sign_in_path)
        return self._parse(sign_in_path, body, model)

    async def aclose(self) -> None:
        """Close the connections."""
        await self._client.aclose()

    def _request(
        self,
        method: str,
        template: str,
        path: Mapping[str, str] | None,
        *,
        params: Params | None,
        headers: Mapping[str, str] | None,
    ) -> httpx.Request:
        url = _fill(template, path) if path else template
        return self._client.build_request(method, url, params=params, headers=headers)

    @staticmethod
    def _parse[M: BaseModel](template: str, body: bytes, model: type[M]) -> M:
        # ``from None``: the parser's message quotes the answer, which may be someone's words.
        try:
            return model.model_validate(json.loads(body))
        except ValidationError as exc:
            raise ProducerShapeError(f"{template}: {exc.error_count()} bad field(s)") from None
        except ValueError:
            raise ProducerShapeError(f"{template}: not JSON") from None

    async def _send(
        self, request: httpx.Request, template: str, max_bytes: int | None = None
    ) -> tuple[bytes, str]:
        limit = max_bytes or self._max_bytes
        await self._pace.acquire()
        started = time.perf_counter()
        status = 0
        try:
            async with asyncio.timeout(self._deadline_s):
                response = await self._client.send(request, stream=True)
                try:
                    status = response.status_code
                    _check_status(response)
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body += chunk
                        if len(body) > limit:
                            raise ProducerShapeError(f"{template}: answer too large")
                finally:
                    await response.aclose()
            media_type = response.headers.get("Content-Type", "").split(";")[0].strip()
            return bytes(body), media_type
        except (httpx.HTTPError, TimeoutError) as exc:
            # ``from None``: the message of an httpx error carries the URL and its query.
            raise ProducerUnavailable(f"{template}: {type(exc).__name__}") from None
        finally:
            log.info(
                "%s %s %s %.0fms",
                request.method,
                template.split("?", maxsplit=1)[0],
                status or "-",
                (time.perf_counter() - started) * 1000,
            )
