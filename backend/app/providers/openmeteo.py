"""Open-Meteo weather adapter — keyless public API, demonstrates a non-stock source."""
from __future__ import annotations

import time

import httpx

from ..models import Instrument, Tick
from .base import Provider

CITIES = {
    "HANOI": ("Hà Nội", 21.03, 105.85),
    "HCMC": ("TP. Hồ Chí Minh", 10.82, 106.63),
    "DANANG": ("Đà Nẵng", 16.05, 108.20),
}


class OpenMeteoProvider(Provider):
    name = "openmeteo"
    kind = "weather"
    poll_interval = 300.0
    description = "Open-Meteo current weather for VN cities (keyless)"

    async def instruments(self) -> list[Instrument]:
        return [Instrument(id=f"{self.name}:{k}.TEMP", symbol=f"{k}.TEMP", name=f"Temperature — {v[0]}",
                           exchange="WX", sector="Weather", source=self.name, kind="weather")
                for k, v in CITIES.items()]

    async def fetch(self) -> list[Tick]:
        lats = ",".join(str(v[1]) for v in CITIES.values())
        lons = ",".join(str(v[2]) for v in CITIES.values())
        async with httpx.AsyncClient(timeout=15) as c:
            r = await c.get("https://api.open-meteo.com/v1/forecast", params={
                "latitude": lats, "longitude": lons,
                "current": "temperature_2m,relative_humidity_2m,precipitation,wind_speed_10m"})
            r.raise_for_status()
        j = r.json()
        rows = j if isinstance(j, list) else [j]
        out = []
        for (k, v), row in zip(CITIES.items(), rows):
            cur = row.get("current", {})
            out.append(Tick(source=self.name, symbol=f"{k}.TEMP", kind="weather",
                            price=float(cur.get("temperature_2m", 0)), ts=time.time(),
                            extra={"city": v[0], "humidity": cur.get("relative_humidity_2m"),
                                   "precip_mm": cur.get("precipitation"), "wind_kmh": cur.get("wind_speed_10m")}))
        return out
