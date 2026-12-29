from __future__ import annotations

from ..config import settings
from .base import Provider
from .openmeteo import OpenMeteoProvider
from .simulated import SimulatedProvider
from .ssi import IBoardProvider, SSIProvider

# Register new adapters here ----------------------------------------------------
REGISTRY: dict[str, type[Provider]] = {
    "simulated": SimulatedProvider,
    "iboard": IBoardProvider,
    "ssi": SSIProvider,
    "openmeteo": OpenMeteoProvider,
}


def build_providers() -> list[Provider]:
    out: list[Provider] = []
    for name in settings.providers:
        cls = REGISTRY.get(name)
        if not cls:
            continue
        if name == "ssi" and not (settings.ssi_consumer_id and settings.ssi_consumer_secret):
            continue  # silently skip when not configured
        out.append(cls())
    return out
