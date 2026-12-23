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


def test_only_the_web_page_joins_the_gates_network() -> None:
    """One network per app: on a shared one, service names such as ``web`` leak between apps."""
    data = overlay()
    assert data["networks"]["gate"] == {"name": "gate_opensuite", "external": True}
    assert set(data["services"]["web"]["networks"]) == {"default", "gate"}
    assert "gate" not in data["services"]["api"]["networks"]


def test_the_web_page_reads_the_gates_secret_and_will_not_start_without_it() -> None:
    web = overlay()["services"]["web"]
    assert web["environment"]["OPENSUITE_GATE_SECRET_FILE"] == "/run/secrets/gate_secret"
    mount = web["volumes"][0]
    assert mount["source"].startswith("${OPENSUITE_GATE_SECRET_FILE:?")
    assert (mount["target"], mount["read_only"]) == ("/run/secrets/gate_secret", True)
    assert mount["bind"] == {"create_host_path": False}
    # The file is mode 600: the container reads it as its owner.
    assert web["user"] == "${OPENSUITE_UID:-1000}:${OPENSUITE_GID:-1000}"


def test_nobody_is_asked_to_sign_in_twice() -> None:
    services = overlay()["services"]
    for service in ("web", "api"):
        assert services[service]["environment"]["OPENSUITE_REQUIRE_SIGNIN"] == "false", service
    web = services["web"]["environment"]
    assert web["ORIGIN"].startswith("https://suite.${OPENSUITE_GATE_DOMAIN:?")
    assert "https://auth.${OPENSUITE_GATE_DOMAIN}/logout" in web["OPENSUITE_SIGNOUT_URL"]


def test_the_web_page_reaches_its_own_api_by_a_name_no_other_project_has() -> None:
    """A bare ``api`` could be any project's service on a network the web page joins."""
    services = overlay()["services"]
    assert services["web"]["environment"]["OPENSUITE_API_URL"] == "http://opensuite-api:8000"
    assert "opensuite-api" in services["api"]["networks"]["default"]["aliases"]


def test_the_api_is_told_of_the_gate_and_the_web_page_gets_its_token() -> None:
    services = overlay()["services"]
    assert services["api"]["environment"]["OPENSUITE_GATE_SECRET_FILE"]
    web = services["web"]
    assert web["environment"]["OPENSUITE_WEB_API_TOKEN_FILE"] == "/run/secrets/web_api_token"
    mount = web["volumes"][1]
    assert mount["source"] == "${OPENSUITE_SECRETS_DIR:-./secrets}/web_api_token"
    assert (mount["target"], mount["read_only"]) == ("/run/secrets/web_api_token", True)
    assert mount["bind"] == {"create_host_path": False}


def test_a_gate_path_left_in_env_does_not_switch_the_api_over_without_the_overlay() -> None:
    base = yaml.safe_load((ROOT / "docker-compose.yaml").read_text(encoding="utf-8"))
    assert base["x-backend"]["environment"]["OPENSUITE_GATE_SECRET_FILE"] == ""
