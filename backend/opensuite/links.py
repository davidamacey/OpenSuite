"""Build each app's Open link from the address the visitor used to reach the page.

The registry holds only ports and paths, so no home-network address is ever stored.
"""

from __future__ import annotations

import re

_HOST = re.compile(
    r"^(?P<name>\[[0-9A-Fa-f:.]{2,45}\]|[A-Za-z0-9_](?:[A-Za-z0-9_.-]{0,252}))(?::\d{1,5})?$"
)


def visitor_hostname(host_header: str) -> str | None:
    """The host part of a ``Host`` header, without its port.

    IPv6 literals keep their brackets. Anything that is not a plain host is refused, because the
    result is placed in a link.
    """
    match = _HOST.match(host_header)
    return match.group("name") if match else None


def is_host_name(value: str) -> bool:
    """Whether the value is a host name or address alone, with no port, scheme or path."""
    return visitor_hostname(value) == value


def app_url(hostname: str, scheme: str, port: int, path: str) -> str:
    """The link to an app on the same host as the page."""
    return f"{scheme}://{hostname}:{port}{path}"
