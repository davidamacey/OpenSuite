#!/usr/bin/env python3
"""Pre-commit hook for a public repo: refuse private addresses, personal e-mails and credentials.

    public_repo_scan.py FILE...

Flags private IPv4 addresses, e-mail addresses (except no-reply, example and git remote forms),
and token or private-key shapes. A line that is deliberately fine carries the marker
``public-scan: ok``. File paths and host names are allowed. The lock file and the licence text
are not scanned: both are copied, not written here.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

PATTERNS = {
    "private IPv4 address": re.compile(
        r"\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b"
    ),
    "e-mail address": re.compile(
        r"\b[\w.+-]+@(?!example\.|users\.noreply\.github\.com)[\w-]+\.[a-z]{2,}\b",
        re.IGNORECASE,
    ),
    "credential": re.compile(
        r"hf_[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}"
        r"|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY"
    ),
}
SKIP_SUFFIXES = {".png", ".gif", ".jpg", ".jpeg", ".webp", ".mp4", ".lock"}
SKIP_NAMES = {"package-lock.json", "LICENSE"}
MARKER = "public-scan: ok"
ALLOWED_EMAILS = {"git@github.com"}
# A decorator written after a backslash-n escape in source would read as an address.
ESCAPE = re.compile(r"\\[nrt]")


def findings(line: str) -> list[str]:
    """What is wrong with one line."""
    if MARKER in line:
        return []
    text = ESCAPE.sub(" ", line)
    return [
        kind
        for kind, pattern in PATTERNS.items()
        for match in pattern.finditer(text)
        if match.group(0).lower() not in ALLOWED_EMAILS
    ]


def main(argv: list[str]) -> int:
    """Scan the given files and print every finding."""
    problems = 0
    for name in argv:
        path = Path(name)
        if path.name in SKIP_NAMES or path.suffix.lower() in SKIP_SUFFIXES or not path.is_file():
            continue
        try:
            lines = path.read_text(errors="strict").splitlines()
        except (UnicodeDecodeError, OSError):
            continue
        for number, line in enumerate(lines, 1):
            for kind in findings(line):
                problems += 1
                sys.stdout.write(f"{name}:{number}: {kind} in a public repo\n")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
