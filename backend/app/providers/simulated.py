"""Simulated Vietnamese equity market (geometric random walk).

Default provider: works 24/7, needs no licence or network, so the Free demo always has
"live" data. Symbols/names are real VN30-style tickers; prices are NOT real quotes.
"""
from __future__ import annotations

import math
import random
import time

from ..models import Instrument, Tick
from .base import Provider

# symbol, name, exchange, sector, reference price (VND thousands)
_UNIVERSE = [
    ("VCB", "Ngân hàng TMCP Ngoại thương Việt Nam", "HOSE", "Banking", 92.0),
    ("BID", "Ngân hàng TMCP Đầu tư và Phát triển Việt Nam", "HOSE", "Banking", 47.0),
    ("CTG", "Ngân hàng TMCP Công thương Việt Nam", "HOSE", "Banking", 35.0),
    ("TCB", "Ngân hàng TMCP Kỹ thương Việt Nam", "HOSE", "Banking", 24.5),
    ("MBB", "Ngân hàng TMCP Quân đội", "HOSE", "Banking", 26.0),
    ("ACB", "Ngân hàng TMCP Á Châu", "HOSE", "Banking", 25.0),
    ("VPB", "Ngân hàng TMCP Việt Nam Thịnh Vượng", "HOSE", "Banking", 19.5),
    ("SSI", "CTCP Chứng khoán SSI", "HOSE", "Securities", 31.0),
    ("VND", "CTCP Chứng khoán VNDIRECT", "HOSE", "Securities", 20.0),
    ("HPG", "CTCP Tập đoàn Hòa Phát", "HOSE", "Steel", 27.0),
    ("VHM", "CTCP Vinhomes", "HOSE", "Real Estate", 42.0),
    ("VIC", "Tập đoàn Vingroup - CTCP", "HOSE", "Real Estate", 196.0),
    ("VRE", "CTCP Vincom Retail", "HOSE", "Real Estate", 28.0),
    ("NVL", "CTCP Tập đoàn Đầu tư Địa ốc No Va", "HOSE", "Real Estate", 14.0),
    ("VNM", "CTCP Sữa Việt Nam", "HOSE", "Consumer Staples", 62.0),
    ("MSN", "CTCP Tập đoàn Masan", "HOSE", "Consumer Staples", 68.0),
    ("SAB", "Tổng CTCP Bia - Rượu - NGK Sài Gòn", "HOSE", "Consumer Staples", 55.0),
    ("MWG", "CTCP Đầu tư Thế giới Di động", "HOSE", "Retail", 60.0),
    ("FPT", "CTCP FPT", "HOSE", "Technology", 118.0),
    ("GAS", "Tổng CTCP Khí Việt Nam", "HOSE", "Energy", 76.0),
    ("PLX", "Tập đoàn Xăng dầu Việt Nam", "HOSE", "Energy", 39.0),
    ("POW", "Tổng CTCP Điện lực Dầu khí Việt Nam", "HOSE", "Utilities", 13.0),
    ("GVR", "Tập đoàn Công nghiệp Cao su Việt Nam", "HOSE", "Materials", 35.0),
    ("VJC", "CTCP Hàng không VietJet", "HOSE", "Aviation", 105.0),
    ("HVN", "Tổng CTCP Hàng không Việt Nam", "HOSE", "Aviation", 30.0),
    ("STB", "Ngân hàng TMCP Sài Gòn Thương Tín", "HOSE", "Banking", 38.0),
    ("SHB", "Ngân hàng TMCP Sài Gòn - Hà Nội", "HNX", "Banking", 12.5),
    ("PVS", "Tổng CTCP Dịch vụ Kỹ thuật Dầu khí", "HNX", "Energy", 36.0),
    ("CEO", "CTCP Tập đoàn C.E.O", "HNX", "Real Estate", 21.0),
    ("BSR", "CTCP Lọc hóa dầu Bình Sơn", "UPCOM", "Energy", 22.0),
]

SECTORS = {s: sector for s, _, _, sector, _ in _UNIVERSE}


class SimulatedProvider(Provider):
    name = "simulated"
    kind = "stock"
    poll_interval = 2.0
    description = "Simulated VN equity market (demo/dev; not real quotes)"

    def __init__(self, seed: int | None = None) -> None:
        self._rng = random.Random(seed)
        self._ref = {s: p for s, _, _, _, p in _UNIVERSE}
        self._px = dict(self._ref)
        self._vol = {s: self._rng.randint(200_000, 5_000_000) for s in self._ref}
        # a slow-moving market factor so stocks co-move (more realistic)
        self._mkt = 0.0

    async def instruments(self) -> list[Instrument]:
        return [Instrument(id=f"{self.name}:{s}", symbol=s, name=n, exchange=e, sector=sec, source=self.name)
                for s, n, e, sec, _ in _UNIVERSE]

    async def fetch(self) -> list[Tick]:
        now = time.time()
        self._mkt = 0.9 * self._mkt + self._rng.gauss(0, 0.0006)
        out: list[Tick] = []
        for s, _, _, sector, _ in _UNIVERSE:
            idio = self._rng.gauss(0, 0.0012)
            self._px[s] = max(0.5, self._px[s] * math.exp(self._mkt + idio))
            ref = self._ref[s]
            # clamp to a ±7 % daily band like HOSE
            self._px[s] = min(ref * 1.07, max(ref * 0.93, self._px[s]))
            self._vol[s] += self._rng.randint(0, 40_000)
            px = round(self._px[s], 2)
            out.append(Tick(source=self.name, symbol=s, kind="stock", price=px,
                            change=round(px - ref, 2), change_pct=round((px / ref - 1) * 100, 2),
                            volume=float(self._vol[s]), ts=now, extra={"sector": sector, "ref": ref}))
        return out
