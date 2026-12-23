from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import respx
import yaml
from fastapi.testclient import TestClient

from conftest import app_entry, registry_data
from opensuite.main import create_app
from opensuite.settings import Settings

PROBE_HOST = "probe.test"


@pytest.fixture
def client(config_dir: Path) -> Iterator[TestClient]:
    settings = Settings(config_dir=config_dir, probe_host=PROBE_HOST, probe_interval_s=60)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(f"http://{PROBE_HOST}:1001/health").respond(200)
        mock.get(f"https://{PROBE_HOST}:1004/").respond(200)
        mock.get(host=PROBE_HOST).mock(side_effect=httpx.ConnectError("refused"))
        with TestClient(create_app(settings)) as test_client:
            wait_until_ready(test_client)
            yield test_client


def wait_until_ready(client: TestClient) -> None:
    deadline = time.monotonic() + 5
    while client.get("/readyz").status_code != 200:
        assert time.monotonic() < deadline, "never became ready"
        time.sleep(0.01)


def cards(client: TestClient, **headers: str) -> dict[str, dict[str, object]]:
    response = client.get("/v1/apps", headers=headers)
    assert response.status_code == 200
    return {app["id"]: app for group in response.json()["groups"] for app in group["apps"]}


def test_the_shape_of_the_page(client: TestClient) -> None:
    body = client.get("/v1/apps", headers={"host": "box:5573"}).json()
    assert body["title"] == "OpenSuite"
    assert body["refresh_seconds"] == 60
    assert [g["name"] for g in body["groups"]] == ["House"]
    first = body["groups"][0]["apps"][0]
    assert set(first) == {
        "id",
        "name",
        "description",
        "icon",
        "status",
        "status_label",
        "checked_at",
        "url",
    }


def test_each_card_carries_its_status(client: TestClient) -> None:
    found = cards(client, host="box:5573")
    assert {k: (v["status"], v["status_label"]) for k, v in found.items()} == {
        "good": ("up", "Up"),
        "broken": ("down", "Down"),
        "later": ("not_installed", "Not installed"),
        "secure": ("up", "Up"),
    }
    assert all(v["checked_at"] for v in found.values())


def test_links_use_the_forwarded_host(client: TestClient) -> None:
    found = cards(client, host="api:8000", **{"x-forwarded-host": "[fd00::7]:5573"})
    assert found["good"]["url"] == "http://[fd00::7]:1001/"
    assert found["secure"]["url"] == "https://[fd00::7]:1004/library/phones"
    assert found["later"]["url"] is None


def test_links_use_the_host_header_without_a_proxy(client: TestClient) -> None:
    assert cards(client, host="kitchen-pc:5574")["good"]["url"] == "http://kitchen-pc:1001/"


def test_a_host_set_on_an_app_wins_over_the_visitor(client: TestClient) -> None:
    found = cards(client, host="kitchen-pc:5573")
    assert found["broken"]["url"] == "http://nas.example.org:1002/"


def test_a_host_that_is_not_a_host_is_refused(client: TestClient) -> None:
    response = client.get("/v1/apps", headers={"x-forwarded-host": "evil.example/path"})
    assert response.status_code == 400
    assert response.json() == {"detail": "unusable Host header"}


def test_healthz_answers(client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}


def test_not_ready_before_the_first_round(config_dir: Path) -> None:
    async def hang(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(30)
        return httpx.Response(200)

    settings = Settings(config_dir=config_dir, probe_host=PROBE_HOST, probe_timeout_s=30)
    with respx.mock(assert_all_called=False) as mock:
        mock.get(host=PROBE_HOST).mock(side_effect=hang)
        with TestClient(create_app(settings)) as test_client:
            assert test_client.get("/readyz").status_code == 503
            found = cards(test_client, host="box")
    assert {v["status"] for v in found.values()} == {"unknown"}


def test_an_app_behind_a_gate_opens_and_is_checked_at_its_own_addresses(tmp_path: Path) -> None:
    gated = app_entry(
        "gated",
        open_url="https://gated.home.example.org/",
        health_url="http://gated-web:8080/health",
    )
    data = registry_data(gated, app_entry("direct", port=1001))
    (tmp_path / "apps.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    settings = Settings(config_dir=tmp_path, probe_host=PROBE_HOST, probe_interval_s=60)
    with respx.mock(assert_all_called=False) as mock:
        mock.get("http://gated-web:8080/health").respond(200)
        mock.get(host=PROBE_HOST).respond(200)
        with TestClient(create_app(settings)) as test_client:
            wait_until_ready(test_client)
            found = cards(test_client, host="suite.home.example.org")
    assert (found["gated"]["status"], found["gated"]["url"]) == (
        "up",
        "https://gated.home.example.org/",
    )
    assert found["direct"]["url"] == "http://suite.home.example.org:1001/"
