"""Which adapters exist, and building the ones that are switched on."""

from __future__ import annotations

from pkgutil import resolve_name

from ..settings import PortalSettings
from .base import AdapterFactory, ProducerAdapter
from .models import ProducerKey

_PACKAGE = "opensuite.portal.producers"
ADAPTER_FACTORIES: dict[ProducerKey, str] = {
    "opentranscribe": f"{_PACKAGE}.opentranscribe:create_adapters",
    "openaudio": f"{_PACKAGE}.openaudio:create_adapters",
    "openprocessor": f"{_PACKAGE}.openprocessor:create_adapters",
    "ring-detector": f"{_PACKAGE}.ring:create_adapters",
    "openpapers": f"{_PACKAGE}.openpapers:create_adapters",
}


def build_adapters(settings: PortalSettings) -> list[ProducerAdapter]:
    """One adapter per account of every enabled producer. The caller closes them."""
    adapters: list[ProducerAdapter] = []
    for key in settings.enabled_producers:
        factory: AdapterFactory = resolve_name(ADAPTER_FACTORIES[key])
        adapters.extend(factory(settings))
    return adapters
