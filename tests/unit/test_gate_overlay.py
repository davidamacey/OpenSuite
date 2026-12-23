"""docker-compose.gate.yaml: the settings that put the web page behind a sign-in gate."""

from __future__ import annotations

from typing import Any

import yaml

from conftest import ROOT


class _Loader(yaml.SafeLoader):
    """Reads Compose's ``!override`` as the value it tags."""


def _override(loader: yaml.SafeLoader, node: yaml.Node) -> Any:
    assert isinstance(node, yaml.SequenceNode)
    return loader.construct_sequence(node)


_Loader.add_constructor("!override", _override)


def overlay() -> dict[str, Any]:
    text = (ROOT / "docker-compose.gate.yaml").read_text(encoding="utf-8")
    loaded: dict[str, Any] = yaml.load(text, Loader=_Loader)
    return loaded


def test_the_web_page_is_published_on_loopback_only() -> None:
    assert overlay()["services"]["web"]["ports"] == ["127.0.0.1:5573:3000"]
    assert "!override" in (ROOT / "docker-compose.gate.yaml").read_text(encoding="utf-8")


def test_the_web_page_and_the_api_join_the_gates_network() -> None:
    data = overlay()
    assert data["networks"]["gate"] == {"name": "homelab_gate", "external": True}
    for service in ("web", "api"):
        assert "gate" in data["services"][service]["networks"], service


def test_nobody_is_asked_to_sign_in_twice() -> None:
    services = overlay()["services"]
    for service in ("web", "api"):
        assert services[service]["environment"]["OPENSUITE_REQUIRE_SIGNIN"] == "false", service
    web = services["web"]["environment"]
    assert web["ORIGIN"].startswith("https://suite.${OPENSUITE_GATE_DOMAIN:?")
    assert "https://auth.${OPENSUITE_GATE_DOMAIN}/logout" in web["OPENSUITE_SIGNOUT_URL"]


def test_the_web_page_reaches_its_own_api_on_a_shared_network() -> None:
    """Other projects on the gate's network may have a service called ``api`` too."""
    services = overlay()["services"]
    assert services["web"]["environment"]["OPENSUITE_API_URL"] == "http://opensuite-api:8000"
    assert "opensuite-api" in services["api"]["networks"]["default"]["aliases"]
