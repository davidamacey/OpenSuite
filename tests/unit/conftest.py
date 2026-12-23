from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from opensuite.portal.sync import tasks

ROOT = Path(__file__).resolve().parents[2]


def app_entry(app_id: str = "one", **over: object) -> dict[str, object]:
    return {
        "id": app_id,
        "name": app_id.title(),
        "group": "house",
        "description": "Does a thing.",
        "icon": "chat",
        "port": 1234,
    } | over


def registry_data(*apps: dict[str, object]) -> dict[str, object]:
    return {"groups": [{"id": "house", "name": "House"}], "apps": list(apps) or [app_entry()]}


@pytest.fixture
def config_dir(tmp_path: Path) -> Path:
    data = registry_data(
        app_entry("good", port=1001, health="/health"),
        app_entry("broken", port=1002, host="nas.example.org"),
        app_entry("later", port=1003, expected=False),
        app_entry("secure", port=1004, scheme="https", path="/library/phones"),
    )
    (tmp_path / "apps.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    return tmp_path


class FakeRedis:
    """The two Redis calls the sync tasks make outside their locks."""

    def __init__(self) -> None:
        self.values: dict[str, bytes] = {}

    def set(self, key: str, value: object) -> None:
        self.values[key] = str(value).encode()

    def get(self, key: str) -> bytes | None:
        return self.values.get(key)


@pytest.fixture
def fake_redis(monkeypatch: pytest.MonkeyPatch) -> FakeRedis:
    fake = FakeRedis()
    monkeypatch.setattr(tasks, "_redis", lambda: fake)
    return fake
