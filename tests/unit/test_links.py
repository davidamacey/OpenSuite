from __future__ import annotations

import pytest

from opensuite.links import app_url, visitor_hostname


@pytest.mark.parametrize(
    ("header", "name"),
    [
        ("127.0.0.1", "127.0.0.1"),
        ("127.0.0.1:5573", "127.0.0.1"),
        ("[::1]", "[::1]"),
        ("[fd00::1:2]:5573", "[fd00::1:2]"),
        ("server.local:5573", "server.local"),
        ("home_box", "home_box"),
    ],
)
def test_the_port_is_taken_off_the_host(header: str, name: str) -> None:
    assert visitor_hostname(header) == name


@pytest.mark.parametrize(
    "header",
    [
        "",
        "evil.example/path",
        "user@example.org",
        "a b",
        "host:port",
        "host:123456",
        "javascript:alert(1)",
        '"><script>',
        "fd00::1",
    ],
)
def test_anything_else_is_refused(header: str) -> None:
    assert visitor_hostname(header) is None


def test_the_link_uses_the_visitor_host_and_the_app_port() -> None:
    assert app_url("[fd00::1]", "https", 5284, "/library") == "https://[fd00::1]:5284/library"
