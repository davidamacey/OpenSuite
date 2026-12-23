from __future__ import annotations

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
