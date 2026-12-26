from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from conftest import ROOT, app_entry, registry_data
from opensuite.registry import Registry, RegistryError, load_registry


def write(directory: Path, name: str, data: object) -> None:
    (directory / name).write_text(yaml.safe_dump(data), encoding="utf-8")


def test_the_committed_example_loads() -> None:
    registry = load_registry(ROOT / "config")
    assert {g.id for g in registry.groups} == {"media_ai", "house", "docs_tools"}
    assert "hearth" in {a.id for a in registry.apps}


def test_the_owner_file_wins_over_the_example(tmp_path: Path) -> None:
    write(tmp_path, "apps.example.yaml", registry_data(app_entry("example")))
    write(tmp_path, "apps.yaml", registry_data(app_entry("mine")))
    assert [a.id for a in load_registry(tmp_path).apps] == ["mine"]


def test_the_example_is_used_without_an_owner_file(tmp_path: Path) -> None:
    write(tmp_path, "apps.example.yaml", registry_data(app_entry("example")))
    assert [a.id for a in load_registry(tmp_path).apps] == ["example"]


@pytest.mark.parametrize("port", [0, -1, 65536, "web"])
def test_a_bad_port_is_refused(tmp_path: Path, port: object) -> None:
    write(tmp_path, "apps.yaml", registry_data(app_entry(port=port)))
    with pytest.raises(RegistryError, match="port"):
        load_registry(tmp_path)


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (registry_data(app_entry("a"), app_entry("a")), "duplicate app id: a"),
        (registry_data(app_entry(group="attic")), "unknown group: one -> attic"),
        (registry_data(app_entry(path="evil.example.org/x")), "path"),
        (registry_data(app_entry(healht="/health")), "healht"),
        (registry_data(app_entry(scheme="javascript")), "scheme"),
    ],
)
def test_a_bad_registry_is_refused(tmp_path: Path, data: object, message: str) -> None:
    write(tmp_path, "apps.yaml", data)
    with pytest.raises(RegistryError, match=message):
        load_registry(tmp_path)


def test_duplicate_group_ids_are_refused() -> None:
    data = registry_data()
    data["groups"] = [{"id": "house", "name": "A"}, {"id": "house", "name": "B"}]
    with pytest.raises(ValueError, match="duplicate group id: house"):
        Registry.model_validate(data)


@pytest.mark.parametrize("content", ["apps: [", ""])
def test_an_unreadable_file_is_refused(tmp_path: Path, content: str) -> None:
    (tmp_path / "apps.yaml").write_text(content, encoding="utf-8")
    with pytest.raises(RegistryError):
        load_registry(tmp_path)


def test_a_missing_file_is_refused(tmp_path: Path) -> None:
    with pytest.raises(RegistryError, match=r"apps\.example\.yaml"):
        load_registry(tmp_path)


@pytest.mark.parametrize("host", ["", "nas.example.org", "[fd00::1]", "kitchen-pc"])
def test_a_host_override_is_a_bare_host(host: str) -> None:
    registry = Registry.model_validate(registry_data(app_entry(host=host)))
    assert registry.apps[0].host == host


@pytest.mark.parametrize("host", ["nas:5473", "http://nas", "nas/path", "a b", "fd00::1"])
def test_a_host_override_with_anything_else_is_refused(host: str) -> None:
    with pytest.raises(ValueError, match="host name or address alone"):
        Registry.model_validate(registry_data(app_entry(host=host)))


def test_open_url_and_health_url_are_unset_by_default() -> None:
    app = Registry.model_validate(registry_data()).apps[0]
    assert (app.open_url, app.health_url) == ("", "")


@pytest.mark.parametrize("field", ["open_url", "health_url"])
@pytest.mark.parametrize(
    "value",
    [
        "hearth.home.example.org",
        "javascript:alert(1)",
        "ftp://files.example.org/",
        "https://someone:secret@example.org/",
        "https://",
    ],
)
def test_an_address_that_is_not_a_plain_web_address_is_refused(field: str, value: str) -> None:
    with pytest.raises(ValueError, match=field):
        Registry.model_validate(registry_data(app_entry(**{field: value})))


def test_the_link_falls_back_to_the_port_on_the_visitors_host() -> None:
    app = Registry.model_validate(registry_data(app_entry(path="/library"))).apps[0]
    assert app.link("nas") == "http://nas:1234/library"
    assert app.link_to("/files/1", "nas") == "http://nas:1234/files/1"


def test_open_url_wins_over_host_port_and_path() -> None:
    entry = app_entry(host="other", path="/library", open_url="https://photos.example.org/library")
    app = Registry.model_validate(registry_data(entry)).apps[0]
    assert app.link("nas") == "https://photos.example.org/library"
    # A page inside the app is on the same origin, not under the Open link's path.
    assert app.link_to("/files/1?t=3", "nas") == "https://photos.example.org/files/1?t=3"


def test_the_example_sets_no_gate_address(tmp_path: Path) -> None:
    # A copy of the example alone: the owner's apps.yaml beside it would win and may set them.
    (tmp_path / "apps.yaml").write_text(
        (ROOT / "config" / "apps.example.yaml").read_text("utf-8"), "utf-8"
    )
    apps = load_registry(tmp_path).apps
    assert [a.id for a in apps if a.open_url or a.health_url] == []


def test_every_app_of_the_example_has_a_gate_address_ready_to_uncomment(tmp_path: Path) -> None:
    text = (ROOT / "config" / "apps.example.yaml").read_text(encoding="utf-8")
    enabled = re.sub(r"^( +)# (open_url|health_url): ", r"\1\2: ", text, flags=re.MULTILINE)
    (tmp_path / "apps.yaml").write_text(enabled.replace("<domain>", "example.org"), "utf-8")
    apps = load_registry(tmp_path).apps
    pattern = re.compile(r"https://[a-z-]+\.home\.example\.org/.*")
    assert [a.id for a in apps if not pattern.fullmatch(a.open_url)] == []
