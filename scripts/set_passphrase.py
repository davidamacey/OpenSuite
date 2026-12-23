#!/usr/bin/env python3
"""Ask for the household passphrase and write its argon2 hash to the secret file.

usage: set_passphrase.py [--file secrets/household_passphrase_argon2]

The passphrase is typed twice, never echoed, printed or stored.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

from argon2 import PasswordHasher

DEFAULT = Path(__file__).resolve().parents[1] / "secrets" / "household_passphrase_argon2"
MIN_CHARS = 10
# The API refuses longer ones (schemas.SessionIn).
MAX_CHARS = 200


def write_private(path: Path, value: str) -> None:
    """Write a file only its owner can read, never readable by others on the way."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        os.fchmod(handle.fileno(), 0o600)
        handle.write(value + "\n")


def main() -> int:
    """0 when the hash was written."""
    parser = argparse.ArgumentParser(description="Set the household passphrase.")
    parser.add_argument("--file", type=Path, default=DEFAULT)
    args = parser.parse_args()
    first = getpass.getpass("New household passphrase: ")
    if not MIN_CHARS <= len(first) <= MAX_CHARS:
        print(f"Use {MIN_CHARS} to {MAX_CHARS} characters.", file=sys.stderr)
        return 1
    if getpass.getpass("Again: ") != first:
        print("The two did not match; nothing was changed.", file=sys.stderr)
        return 1
    write_private(args.file, PasswordHasher().hash(first))
    print(f"Written to {args.file}. Restart the api to use it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
