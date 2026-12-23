"""The app registry: which apps exist, where they listen and how to check them."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Literal, Self

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from .links import is_host_name

OWNER_FILE = "apps.yaml"
EXAMPLE_FILE = "apps.example.yaml"

Icon = Literal[
    "transcript",
    "audio",
    "voice",
    "photos",
    "scissors",
    "video",
    "chat",
    "doorbell",
    "phone",
    "book",
    "grid",
]
_SLUG = r"^[a-z0-9][a-z0-9_-]{0,39}$"
_PATH = r"^/[^\s]*$"


class RegistryError(ValueError):
    """The registry file is missing or not usable."""


class Group(BaseModel):
    """A heading on the page."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=_SLUG)
    name: str = Field(min_length=1, max_length=60)


class AppEntry(BaseModel):
    """One app.

    ``host`` is normally empty. A host name belongs only in the owner's git-ignored file.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=_SLUG)
    name: str = Field(min_length=1, max_length=60)
    group: str
    description: str = Field(min_length=1, max_length=160)
    icon: Icon
    scheme: Literal["http", "https"] = "http"
    host: str = ""
    port: int = Field(ge=1, le=65535)
    path: str = Field(default="/", pattern=_PATH)
    health: str = Field(default="/", pattern=_PATH)
    health_port: int | None = Field(default=None, ge=1, le=65535)
    tls_verify: bool = True
    expected: bool = True

    @field_validator("host")
    @classmethod
    def _check_host(cls, value: str) -> str:
        if value and not is_host_name(value):
            raise ValueError("must be a host name or address alone, without scheme, port or path")
        return value


class Registry(BaseModel):
    """The whole registry file."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    title: str = Field(default="OpenSuite", min_length=1, max_length=60)
    groups: list[Group] = Field(min_length=1, max_length=20)
    apps: list[AppEntry] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def _check_references(self) -> Self:
        for kind, ids in (
            ("app", [a.id for a in self.apps]),
            ("group", [g.id for g in self.groups]),
        ):
            repeated = sorted(i for i, n in Counter(ids).items() if n > 1)
            if repeated:
                raise ValueError(f"duplicate {kind} id: {', '.join(repeated)}")
        known = {g.id for g in self.groups}
        unknown = sorted(f"{a.id} -> {a.group}" for a in self.apps if a.group not in known)
        if unknown:
            raise ValueError(f"unknown group: {', '.join(unknown)}")
        return self


def registry_path(config_dir: Path) -> Path:
    """The owner's copy when it exists, else the committed example."""
    owner = config_dir / OWNER_FILE
    return owner if owner.is_file() else config_dir / EXAMPLE_FILE


def load_registry(config_dir: Path) -> Registry:
    """Read and validate the registry.

    Raises:
        RegistryError: the file cannot be read, is not YAML or does not validate.
    """
    path = registry_path(config_dir)
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return Registry.model_validate(data)
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        raise RegistryError(f"{path}: {exc}") from exc
