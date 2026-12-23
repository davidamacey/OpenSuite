"""Behind a sign-in gate, the API answers only the web server and the Hearth tool."""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_portal_routes import app_for, unreachable

from opensuite.portal import embed

WEB = secrets.token_hex(32)
TOOL = secrets.token_hex(32)
AS_WEB = {"X-Web-Token": WEB}
AS_TOOL = {"Authorization": f"Bearer {TOOL}"}
STRANGERS: list[dict[str, str]] = [
    {},
    {"X-Web-Token": ""},
    {"X-Web-Token": f"{WEB}x"},
    {"X-Web-Token": TOOL},
    {"Authorization": f"Bearer {WEB}"},
    {"Authorization": "Bearer someone"},
    {"Authorization": TOOL},
]
GATE: dict[str, object] = {
    "gate_secret_file": "/run/secrets/gate_secret",
    "require_signin": False,
    "web_api_token": WEB,
    "tool_token_sha256": hashlib.sha256(TOOL.encode()).hexdigest(),
}


def no_weights(_: object) -> None:
    raise OSError("no weights here")


@pytest.fixture
def client(config_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(embed, "EMBEDDER_FACTORY", "test_gate_guard:no_weights")
    with TestClient(unreachable(config_dir, **GATE)) as http:
        yield http


@pytest.mark.parametrize("headers", STRANGERS)
def test_a_stranger_on_the_apis_network_gets_nothing(
    client: TestClient, headers: dict[str, str]
) -> None:
    for method, path in [
        ("GET", "/v1/apps"),
        ("GET", "/v1/search?q=dog"),
        ("POST", "/v1/ask"),
        ("GET", "/v1/index/status"),
        ("POST", "/v1/session"),
        ("GET", "/metrics"),
        ("GET", "/readyz"),
        ("GET", "/docs"),
        ("GET", "/openapi.json"),
    ]:
        response = client.request(method, path, headers=headers)
        assert response.status_code == 401, path
        assert response.json() == {"code": "signin_required", "message": "Please sign in."}


def test_the_health_check_stays_open(client: TestClient) -> None:
    assert client.get("/healthz").status_code == 200


def test_the_web_server_is_served(client: TestClient) -> None:
    assert client.get("/v1/apps", headers=AS_WEB).status_code == 200
    # Past the guard to the index, which is down here.
    assert client.get("/v1/index/status", headers=AS_WEB).status_code == 503


def test_the_tool_reads_what_it_reads_with_sign_in_on(client: TestClient) -> None:
    assert client.get("/v1/apps", headers=AS_TOOL).status_code == 200
    assert client.get("/v1/search?q=dog", headers=AS_TOOL).status_code == 503
    assert client.get("/v1/index/status", headers=AS_TOOL).status_code == 401


def test_without_a_gate_nothing_changes(config_dir: Path) -> None:
    with TestClient(app_for(config_dir, web_api_token=WEB, require_signin=False)) as http:
        assert http.get("/v1/apps").status_code == 200
        assert http.get("/metrics").status_code == 200


@pytest.mark.parametrize("token", [None, "short"])
def test_a_gate_without_a_usable_web_token_stops_the_start(
    config_dir: Path, token: str | None
) -> None:
    with pytest.raises(ValueError, match="web_api_token"):
        app_for(config_dir, **(GATE | {"web_api_token": token}))
