"""Write the OpenAPI contract to ``contracts/openapi.json``.

usage: python -m opensuite.export_openapi [--check] [PATH]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .main import create_app

DEFAULT = Path("contracts/openapi.json")


def contract_text() -> str:
    """The contract as the file holds it."""
    return json.dumps(create_app().openapi(), indent=2, sort_keys=True) + "\n"


def main() -> int:
    """Write the contract, or with ``--check`` report that the file is out of date."""
    parser = argparse.ArgumentParser(description="Export the OpenAPI contract.")
    parser.add_argument("path", nargs="?", type=Path, default=DEFAULT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    text = contract_text()
    if not args.check:
        args.path.parent.mkdir(parents=True, exist_ok=True)
        args.path.write_text(text, encoding="utf-8")
        return 0
    if args.path.is_file() and args.path.read_text(encoding="utf-8") == text:
        return 0
    sys.stderr.write(f"{args.path} is out of date: run python -m opensuite.export_openapi\n")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
