#!/usr/bin/env python3
"""Write the docs site's reference pages from the code, so that they cannot drift.

* ``docs-site/docs/reference/configuration.md`` from the settings classes (names, types, defaults)
  and ``.env.example`` (sections and descriptions)
* ``docs-site/docs/reference/api.md`` from ``contracts/openapi.json``

Run it after a change to either source; ``--check`` writes nothing and fails on a stale page (the
``docs-reference-current`` hook). It also fails when a setting has no entry in ``.env.example``,
when ``.env.example`` or a compose file names a variable nothing reads, and when a secret has no
description here.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import types
import typing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Run from the repository: the package is not installed.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from pydantic import SecretStr
from pydantic.fields import FieldInfo

from opensuite.portal.settings import PortalSettings
from opensuite.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
CONFIGURATION = ROOT / "docs-site/docs/reference/configuration.md"
API = ROOT / "docs-site/docs/reference/api.md"
ENV_EXAMPLE = ROOT / ".env.example"
# The files that read .env: the stack, its overlay for published images and the gate overlay.
COMPOSE_FILES = (
    ROOT / "docker-compose.yaml",
    ROOT / "docker-compose.prod.yml",
    ROOT / "docker-compose.gate.yaml",
)
CONTRACT = ROOT / "contracts/openapi.json"
PREFIX = "OPENSUITE_"
METHODS = ("get", "post", "put", "patch", "delete")
# Compose gives these a value of its own, so the example's is the one that applies.
SET_BY_COMPOSE = frozenset({"OPENSUITE_DB_HOST", "OPENSUITE_REDIS_URL", "OPENSUITE_MODELS_DIR"})
# Every secret of the settings, and who makes its file.
SECRETS = {
    "db_password": ("`scripts/make_secrets.sh`", "Password of the Postgres role."),
    "session_secret": ("`scripts/make_secrets.sh`", "Key of the sign-in sessions."),
    "cursor_secret": ("`scripts/make_secrets.sh`", "Key that signs result-page cursors."),
    "tool_token_sha256": (
        "`scripts/make_secrets.sh`",
        "SHA-256 of the Open WebUI tool's token. The token itself is in `secrets-hearth/`.",
    ),
    "web_api_token": (
        "`scripts/make_secrets.sh`",
        "Token the web server shows the API when a sign-in gate is in front.",
    ),
    "household_passphrase_argon2": (
        "`scripts/set_passphrase.py`",
        "Argon2 hash of the household passphrase.",
    ),
    "ot_password": ("You", "Password of the OpenTranscribe reader account."),
    "llm_api_key": (
        "You",
        "Anthropic API key for Ask. With the provider `openai`, the model server's key, if it "
        "asks for one.",
    ),
}
# Secrets an adapter reads by name, outside the settings classes.
ADAPTER_SECRETS = (
    (
        "op_key_<slug>",
        "You",
        "Reader key of one OpenProcessor library, named in `OPENSUITE_OP_LIBRARIES`.",
    ),
    (
        "oa_token",
        "You, only if needed",
        "OpenAudio read token, once that app issues one. While it is set, previews are off.",
    ),
    (
        "ring_read_token",
        "You",
        "Ring Detector's read-only token (its `READ_TOKEN`). Without it, it is not read.",
    ),
)
ENTRY = re.compile(r"^([A-Z][A-Z0-9_]*)=(.*)$")


class Drift(Exception):
    """The sources disagree with each other."""


@dataclass(frozen=True)
class Variable:
    """One entry of ``.env.example``."""

    section: str
    name: str
    example: str
    description: str


def cell(text: str) -> str:
    """Keep braces, angle brackets and pipes literal in a table cell that is also parsed as MDX."""
    return re.sub(r"[|<>{}]", lambda match: f"&#{ord(match[0])};", text)


def code(value: str) -> str:
    """A code span for a table cell, or a word for nothing."""
    return f"`{value}`" if value else "empty"


def env_variables(text: str) -> list[Variable]:
    """The variables of ``.env.example``; one comment block describes the names under it."""
    found: list[Variable] = []
    section, described = "", ""
    comment: list[str] = []
    for line in text.splitlines():
        if line.startswith("## "):
            section, comment, described = line[3:].strip(), [], ""
        elif line.startswith("#"):
            comment.append(line.lstrip("#").strip())
        elif match := ENTRY.match(line):
            described = " ".join(comment) or described
            comment = []
            if not section or not described:
                raise Drift(f".env.example: {match[1]} needs a section and a comment")
            found.append(Variable(section, match[1], match[2], described))
        else:
            comment, described = [], ""
    return found


def type_name(annotation: Any) -> str:
    """A setting's type in words a person configures with."""
    origin = typing.get_origin(annotation)
    if origin is typing.Annotated:
        return type_name(typing.get_args(annotation)[0])
    if origin is typing.Literal:
        return " or ".join(f"`{value}`" for value in typing.get_args(annotation))
    if origin is tuple:
        return "comma-separated list"
    if origin in (types.UnionType, typing.Union):
        return type_name(typing.get_args(annotation)[0])
    names = {bool: "true or false", int: "whole number", float: "number", str: "text", Path: "path"}
    return names.get(annotation, "URL")


def example_type(example: str) -> str:
    """The type of a variable that no settings class has, read off its example value."""
    if example.isdigit():
        return "whole number"
    return "true or false" if example in ("true", "false") else "text"


def default_text(field: FieldInfo) -> str:
    """The default as it would be written in ``.env``."""
    value = field.get_default(call_default_factory=True)
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, tuple):
        return ",".join(str(item) for item in value)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def settings_fields() -> dict[str, FieldInfo]:
    """Every setting of the Home and portal classes by its variable name, secrets left out."""
    fields = {**Settings.model_fields, **PortalSettings.model_fields}
    return {
        f"{PREFIX}{name.upper()}": field
        for name, field in fields.items()
        if field.annotation != SecretStr | None
    }


def check_variables(variables: list[Variable], compose: str) -> None:
    """``.env.example``, the settings and the compose files name the same variables."""
    settings = settings_fields()
    listed = [variable.name for variable in variables]
    problems = [f"{name}: listed twice" for name in sorted(set(listed)) if listed.count(name) > 1]
    problems += [
        f"{name}: a setting that .env.example lacks" for name in settings if name not in listed
    ]
    problems += [
        f"{name}: in .env.example, but neither a setting nor used by a compose file"
        for name in listed
        if name not in settings and not re.search(rf"\b{name}\b", compose)
    ]
    problems += [
        f"{name}: a compose file takes it from .env, but .env.example lacks it"
        for name in sorted(set(re.findall(r"(?<!\$)\$\{([A-Z][A-Z0-9_]*)", compose)))
        if name not in listed
    ]
    secrets = {
        name
        for name, field in PortalSettings.model_fields.items()
        if field.annotation == SecretStr | None
    }
    problems += [f"secret {name}: not described" for name in sorted(secrets - set(SECRETS))]
    problems += [f"secret {name}: no longer exists" for name in sorted(set(SECRETS) - secrets)]
    if problems:
        raise Drift("\n".join(problems))


def _page(position: int, title: str, source: str, body: list[str]) -> str:
    head = [
        "---",
        f"sidebar_position: {position}",
        "---",
        "",
        f"# {title}",
        "",
        f"This page is generated from {source} by `scripts/docs_reference.py`. Do not edit it.",
        "",
    ]
    return "\n".join(head + body).rstrip() + "\n"


def render_configuration(variables: list[Variable]) -> str:
    """The configuration page."""
    settings = settings_fields()
    body = [
        "Non-secret settings go in `.env` next to `docker-compose.yaml`. An empty value means the",
        "default. Secrets are files (see [secrets](../getting-started/secrets.md)).",
    ]
    section = ""
    for variable in variables:
        if variable.section != section:
            section = variable.section
            body += ["", f"## {section}", "", "| Variable | Default | Type | Meaning |"]
            body += ["| --- | --- | --- | --- |"]
        field = settings.get(variable.name)
        if field is None or variable.name in SET_BY_COMPOSE:
            default = variable.example
        else:
            default = default_text(field)
        kind = type_name(field.annotation) if field else example_type(variable.example)
        meaning = cell(variable.description)
        body.append(f"| `{variable.name}` | {code(default)} | {kind} | {meaning} |")
    body += ["", "## Secret files", ""]
    body += [
        "Each is a file `secrets/<name>`, read by the containers as `/run/secrets/<name>`. Outside",
        "Docker, `OPENSUITE_<NAME>_FILE` names the file.",
        "",
        "| File | Made by | What it is |",
        "| --- | --- | --- |",
    ]
    body += [f"| `{name}` | {who} | {cell(what)} |" for name, (who, what) in SECRETS.items()]
    body += [f"| `{name}` | {who} | {what} |" for name, who, what in ADAPTER_SECRETS]
    return _page(1, "Configuration reference", "the settings classes and `.env.example`", body)


def _parameters(operation: dict[str, Any]) -> str:
    names = [
        f"`{parameter['name']}`{'' if parameter.get('required') else ' (optional)'}"
        for parameter in operation.get("parameters", [])
        if parameter["in"] == "query"
    ]
    return ", ".join(names) or "none"


def render_api(contract: dict[str, Any]) -> str:
    """The route table."""
    body = [
        f"Every route of the API, version {contract['info']['version']}. The wire format is in",
        "`contracts/openapi.json`. The browser only talks to the web server, which passes calls",
        "on.",
        "Who may call a route is described on the [security page](../architecture/security.md).",
        "",
        "| Method | Path | What it does | Query parameters |",
        "| --- | --- | --- | --- |",
    ]
    for path, item in contract["paths"].items():
        for method in METHODS:
            if not (operation := item.get(method)):
                continue
            text = operation.get("description") or operation.get("summary") or ""
            note = " ".join(text.split("\n\n")[0].split())
            body.append(
                f"| {method.upper()} | `{path}` | {cell(note)} | {_parameters(operation)} |"
            )
    return _page(2, "API reference", "`contracts/openapi.json`", body)


def render() -> dict[Path, str]:
    """Every generated page."""
    variables = env_variables(ENV_EXAMPLE.read_text(encoding="utf-8"))
    compose = "\n".join(path.read_text(encoding="utf-8") for path in COMPOSE_FILES)
    check_variables(variables, compose)
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))
    return {CONFIGURATION: render_configuration(variables), API: render_api(contract)}


def main() -> int:
    """Write the pages, or with ``--check`` report the stale ones."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--check", action="store_true", help="fail on a stale page, write nothing")
    check = parser.parse_args().check
    try:
        pages = render()
    except Drift as drift:
        sys.stderr.write(f"docs_reference: the sources disagree\n{drift}\n")
        return 1
    stale = [
        path
        for path, text in pages.items()
        if not path.is_file() or path.read_text(encoding="utf-8") != text
    ]
    if check:
        for path in stale:
            name = path.relative_to(ROOT)
            sys.stderr.write(f"docs_reference: {name} is stale: run scripts/docs_reference.py\n")
        return 1 if stale else 0
    for path in stale:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(pages[path], encoding="utf-8")
        sys.stdout.write(f"wrote {path.relative_to(ROOT)}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
