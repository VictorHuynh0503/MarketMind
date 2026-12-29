from __future__ import annotations

from abc import ABC, abstractmethod

from ..models import Instrument, Tick


class Provider(ABC):
    """Adapter contract. To add an API: subclass, implement the 3 members, register in __init__.py."""

    name: str = "base"
    kind: str = "stock"
    poll_interval: float = 5.0       # seconds between fetch() calls
    description: str = ""

    @abstractmethod
    async def instruments(self) -> list[Instrument]:
        """Static catalogue for the search index."""

    @abstractmethod
    async def fetch(self) -> list[Tick]:
        """Return the latest normalised ticks. Raise on failure — the runner handles back-off."""

    async def persist(self, ticks: list[Tick]) -> None:
        """Optional: store fetched ticks."""

    async def restore(self) -> list[Tick]:
        """Optional: last stored ticks, published at startup before the first fetch."""
        return []
