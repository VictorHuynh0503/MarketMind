from __future__ import annotations

import time
from dataclasses import dataclass, field, asdict


@dataclass
class Tick:
    """Normalised data point from any provider."""
    source: str            # provider name, e.g. "ssi", "simulated", "openmeteo"
    symbol: str            # e.g. "VCB", "HANOI.TEMP"
    kind: str              # "stock" | "weather" | "index" | ...
    price: float
    change: float = 0.0
    change_pct: float = 0.0
    volume: float = 0.0
    ts: float = field(default_factory=time.time)
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Instrument:
    id: str
    symbol: str
    name: str
    exchange: str
    sector: str
    source: str
    kind: str = "stock"

    def to_dict(self) -> dict:
        return asdict(self)
