"""The portal's HTTP routes: thin adapters over the services of ``search``, ``ask`` and ``auth``.

Each ``get_*`` provider answers 503 ``not_ready`` until the service behind it is wired here.
"""

from __future__ import annotations

from collections.abc import AsyncIterable, AsyncIterator, Callable, Coroutine
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.routing import APIRoute
from fastapi.sse import EventSourceResponse, ServerSentEvent
from prometheus_client import generate_latest
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.ext.asyncio import AsyncSession

from ..links import visitor_hostname
from .ask import AskService
from .auth import LoginLimiter, SessionStore, ToolTokenVerifier
from .errors import ErrorCode, PortalError, not_ready
from .resources import PortalResources
from .schemas import (
    AskEvent,
    AskIn,
    ContextOut,
    ErrorEnvelope,
    SearchOut,
    SearchParams,
    SessionIn,
    SessionOut,
    StatusOut,
)
from .search import LibraryService, SearchService

_UNAVAILABLE = (PoolTimeoutError, OperationalError, RedisConnectionError, RedisTimeoutError)


def _refusal(error: PortalError) -> JSONResponse:
    headers = {"Retry-After": str(error.retry_after)} if error.retry_after is not None else None
    body = ErrorEnvelope(code=error.code, message=error.message)
    return JSONResponse(body.model_dump(), error.status, headers=headers)


def _invalid(error: RequestValidationError) -> PortalError:
    # The details quote the input, which may be a passphrase or a search: none of it is returned.
    in_body = any(detail["loc"][0] == "body" for detail in error.errors())
    code: ErrorCode = "bad_request" if in_body else "bad_filter"
    return PortalError(400, code, "The request is not valid.")


class PortalRoute(APIRoute):
    """Answers every refusal of a portal route in one envelope."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        """Wrap FastAPI's handler with the portal's error answers."""
        handler = super().get_route_handler()

        async def answer(request: Request) -> Response:
            try:
                return await handler(request)
            except PortalError as error:
                return _refusal(error)
            except RequestValidationError as error:
                return _refusal(_invalid(error))
            except _UNAVAILABLE:
                return _refusal(
                    PortalError(503, "index_unavailable", "The index is busy.", retry_after=5)
                )

        return answer


# "4XX" also keeps FastAPI from documenting its own 422, which these routes never send.
router = APIRouter(
    route_class=PortalRoute,
    responses={"4XX": {"model": ErrorEnvelope}, 503: {"model": ErrorEnvelope}},
)


def get_resources(request: Request) -> PortalResources:
    """The process's pool and clients."""
    resources: PortalResources = request.app.state.portal
    return resources


Resources = Annotated[PortalResources, Depends(get_resources)]


async def get_session(resources: Resources) -> AsyncIterator[AsyncSession]:
    """One database session per request; it takes a connection on its first query."""
    async with resources.sessions() as session:
        yield session


def get_session_store() -> SessionStore:
    """Sign-in sessions."""
    raise not_ready()


def get_tool_tokens() -> ToolTokenVerifier:
    """The Open WebUI tool's token."""
    raise not_ready()


def get_login_limiter() -> LoginLimiter:
    """The limit on sign-in attempts."""
    raise not_ready()


def get_search_service() -> SearchService:
    """Search."""
    raise not_ready()


def get_library_service() -> LibraryService:
    """One asset, its thumbnail and the state of the index."""
    raise not_ready()


def get_ask_service() -> AskService:
    """Questions."""
    raise not_ready()


def get_hostname(
    host: Annotated[str, Header()] = "",
    x_forwarded_host: Annotated[str | None, Header()] = None,
) -> str:
    """The host the visitor typed, for links: the web and the tool send ``X-Forwarded-Host``."""
    name = visitor_hostname(x_forwarded_host or host)
    if name is None:
        raise PortalError(400, "bad_request", "Unusable Host header.")
    return name


def _bearer(authorization: Annotated[str, Header()] = "") -> str | None:
    scheme, _, token = authorization.partition(" ")
    return token if scheme.lower() == "bearer" and token else None


Token = Annotated[str | None, Depends(_bearer)]
Sessions = Annotated[SessionStore, Depends(get_session_store)]


def _sign_in_required() -> PortalError:
    return PortalError(401, "signin_required", "Please sign in.")


async def require_session(resources: Resources, sessions: Sessions, token: Token) -> None:
    """A signed-in person, unless sign-in is switched off."""
    if not resources.settings.require_signin:
        return
    if token is None or not await sessions.verify(token):
        raise _sign_in_required()


async def require_session_or_tool(
    resources: Resources,
    sessions: Sessions,
    tools: Annotated[ToolTokenVerifier, Depends(get_tool_tokens)],
    token: Token,
) -> None:
    """A signed-in person or the Open WebUI tool; for read routes only."""
    if not resources.settings.require_signin:
        return
    if token is None or not (tools.verify(token) or await sessions.verify(token)):
        raise _sign_in_required()


SIGNED_IN = [Depends(require_session)]
SIGNED_IN_OR_TOOL = [Depends(require_session_or_tool)]
Hostname = Annotated[str, Depends(get_hostname)]
Library = Annotated[LibraryService, Depends(get_library_service)]


@router.post("/v1/session")
async def sign_in(
    body: SessionIn,
    request: Request,
    sessions: Sessions,
    limiter: Annotated[LoginLimiter, Depends(get_login_limiter)],
    x_forwarded_for: Annotated[str | None, Header()] = None,
) -> SessionOut:
    """Exchange the household passphrase for a session token."""
    # The web overwrites this header with the visitor's address; it is not appended to.
    client = (x_forwarded_for or "").split(",")[0].strip() or (
        request.client.host if request.client else "unknown"
    )
    wait = await limiter.hit(client)
    if wait is not None:
        raise PortalError(429, "rate_limited", "Too many tries. Wait a moment.", retry_after=wait)
    session = await sessions.login(body.passphrase.get_secret_value())
    if session is None:
        raise PortalError(401, "signin_failed", "That passphrase is not right.")
    return SessionOut(token=session.token, expires_at=session.expires_at)


@router.delete("/v1/session", status_code=status.HTTP_204_NO_CONTENT, dependencies=SIGNED_IN)
async def sign_out(sessions: Sessions, token: Token) -> None:
    """End the session."""
    if token is not None:
        await sessions.logout(token)


@router.get("/v1/search", dependencies=SIGNED_IN_OR_TOOL)
async def search(
    params: Annotated[SearchParams, Query()],
    service: Annotated[SearchService, Depends(get_search_service)],
    hostname: Hostname,
) -> SearchOut:
    """Moments that match, across the apps."""
    return await service.search(params, host=hostname)


@router.get("/v1/assets/{asset}/context", dependencies=SIGNED_IN_OR_TOOL)
async def asset_context(
    asset: UUID,
    library: Library,
    hostname: Hostname,
    t: Annotated[float, Query(ge=0)] = 0,
    span: Annotated[float, Query(gt=0, le=300)] = 60,
) -> ContextOut:
    """An asset's lines around one time, and how to play or open it."""
    return await library.context(asset, t=t, span_s=span, host=hostname)


@router.get(
    "/v1/assets/{asset}/thumbnail",
    dependencies=SIGNED_IN,
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}, "image/png": {}, "image/webp": {}}}},
)
async def asset_thumbnail(asset: UUID, library: Library) -> Response:
    """A small picture, fetched from the app that has it."""
    thumbnail = await library.thumbnail(asset)
    return Response(
        thumbnail.content,
        media_type=thumbnail.content_type,
        headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"},
    )


async def _ask_slot(
    service: Annotated[AskService, Depends(get_ask_service)],
) -> AsyncIterator[AskService]:
    # Taken before the stream starts, so that a full house is still a 429 answer.
    async with service.slot():
        yield service


@router.post(
    "/v1/ask",
    dependencies=SIGNED_IN_OR_TOOL,
    response_class=EventSourceResponse,
    responses={
        200: {"model": AskEvent},
        # Refusals are JSON, not events.
        "4XX": {
            "description": "Client Error",
            "content": {
                "application/json": {"schema": {"$ref": "#/components/schemas/ErrorEnvelope"}}
            },
        },
        503: {
            "description": "Service Unavailable",
            "content": {
                "application/json": {"schema": {"$ref": "#/components/schemas/ErrorEnvelope"}}
            },
        },
    },
)
async def ask(
    body: AskIn, service: Annotated[AskService, Depends(_ask_slot)], hostname: Hostname
) -> AsyncIterable[ServerSentEvent]:
    """Answer a question from the archive, with numbered citations, as server-sent events."""
    async for event in service.answer(body, host=hostname):
        yield ServerSentEvent(event=event.event, data=event)


@router.get("/v1/index/status", dependencies=SIGNED_IN)
async def index_status(library: Library) -> StatusOut:
    """Each account's last synchronisation."""
    return await library.status()


@router.get("/metrics", response_class=PlainTextResponse, include_in_schema=False)
async def metrics() -> PlainTextResponse:
    """Prometheus counters of this process. The web does not pass this route on."""
    return PlainTextResponse(generate_latest())
