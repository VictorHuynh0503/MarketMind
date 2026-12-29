"""Historical price and volume of one ticker, and detection of chat questions that ask for it."""
from __future__ import annotations

import asyncio
import logging
import math
import re
import time
from datetime import datetime, timedelta, timezone

from ...models import Instrument
from ...search import fold
from . import store
from .client import IBoardClient
from .endpoints import chart_history

log = logging.getLogger("ssi")

ICT = timezone(timedelta(hours=7))
BAR_S = 15 * 60          # intraday candles are returned as 15-minute bars
FRESH_S = 60             # do not ask SSI again for the same candles within this time
DEFAULT_DAYS = 30
MAX_DAYS = 365

_UNITS = {"day": 1, "ngay": 1, "session": 1.4, "phien": 1.4, "week": 7, "tuan": 7, "month": 30, "thang": 30,
          "year": 365, "nam": 365}
_UNIT_RE = "|".join(_UNITS)
_KEYWORDS = re.compile(r"\b(histor\w*|lich su|qua khu|ohlcv?|candles?|json)\b")


# ----------------------------------------------------------------------------- chat intent
def parse_days(question: str) -> int | None:
    """'last 2 weeks' -> 14, '10 phiên' -> 14, 'last month' / 'tháng qua' -> 30, no period -> None."""
    q = fold(question)
    m = re.search(rf"\b(\d{{1,4}})[\s-]*({_UNIT_RE})s?\b", q)
    if m:
        return min(MAX_DAYS, max(1, math.ceil(int(m[1]) * _UNITS[m[2]])))
    m = re.search(rf"\b(?:last|past|previous) ({_UNIT_RE})\b|\b({_UNIT_RE}) (?:qua|truoc)\b", q)
    return math.ceil(_UNITS[m[1] or m[2]]) if m else None


def find_symbol(text: str, catalog: dict[str, Instrument]) -> str | None:
    words = re.findall(r"[A-Za-z0-9]+", text)
    found = [w for w in words if w in catalog] or [w.upper() for w in words if w.upper() in catalog]
    # "FPT in VND": VND is also a ticker, so prefer any other match
    return next((s for s in found if s != "VND"), found[0] if found else None)


def detect(question: str, previous: list[str], catalog: dict[str, Instrument]) -> tuple[str, int] | None:
    """(symbol, days) when the question asks for historical data. The ticker may come from an earlier question."""
    days = parse_days(question)
    if days is None and not _KEYWORDS.search(fold(question)):
        return None
    for text in [question, *reversed(previous)]:
        if symbol := find_symbol(text, catalog):
            return symbol, days or DEFAULT_DAYS
    return None


# ----------------------------------------------------------------------------- data
def _bars(candles: list[store.Candle]) -> list[store.Candle]:
    """One-minute candles -> 15-minute bars."""
    out: dict[float, list] = {}
    for ts, o, h, l, c, v in candles:
        b = out.setdefault(ts // BAR_S * BAR_S, [o, h, l, c, 0.0])
        b[1], b[2], b[3], b[4] = max(b[1], h), min(b[2], l), c, b[4] + v
    return [(ts, *b) for ts, b in out.items()]


def _content(symbol: str, unit: str, daily: bool, candles: list[dict], s: dict, lang: str) -> str:
    n, first, last = len(candles), candles[0]["time"], candles[-1]["time"]
    if not daily:
        first, last = first[:16].replace("T", " "), last[11:16]
    vol = f"{s['total_volume']:,}"
    if lang == "vi":
        u = "nghìn đồng" if unit == "thousand VND" else "điểm"
        return (f"{symbol} từ {first} đến {last} ({n} {'phiên' if daily else 'nến 15 phút'}): giá cuối {s['close']} {u}, "
                f"thay đổi {s['change_pct']:+}% so với giá mở cửa đầu kỳ. Cao nhất {s['high']}, thấp nhất {s['low']}. "
                f"Tổng khối lượng {vol}.")
    return (f"{symbol} from {first} to {last} ({n} {'sessions' if daily else '15-minute bars'}): last price {s['close']} "
            f"{unit}, {s['change_pct']:+}% from the first open. High {s['high']}, low {s['low']}. Total volume {vol}.")


class TickerHistory:
    def __init__(self, client: IBoardClient) -> None:
        self._client = client
        self._fetched: dict[tuple[str, str], tuple[float, int]] = {}     # (symbol, resolution) -> (when, days)

    async def load(self, symbol: str, resolution: str, days: int, fresh: float = FRESH_S) -> list[store.Candle]:
        """Refresh candles from SSI into SQLite, then read them back. SSI errors fall back to stored candles."""
        now = time.time()
        at, had = self._fetched.get((symbol, resolution), (0.0, 0))
        since = now - days * 86400
        if now - at > fresh or had < days:
            try:
                # everything older than the last call is already stored
                start = since if had < days else max(since, at - 2 * 86400)
                d = await self._client.get(chart_history(symbol, resolution, int(start), int(now)), cache=False)
                rows = [tuple(map(float, r)) for r in zip(d["t"], d["o"], d["h"], d["l"], d["c"], d["v"])]
                await asyncio.to_thread(store.save_candles, symbol, resolution, rows)
                self._fetched[(symbol, resolution)] = (now, max(days, had))
            except Exception as e:  # noqa: BLE001
                log.warning("history %s/%s failed, using stored candles: %s", symbol, resolution, e)
        return store.candles(symbol, resolution, since)

    async def get(self, ins: Instrument, days: int, max_days: int, lang: str = "en") -> dict | None:
        """JSON history of one ticker, or None when there is no data.

        One day gives 15-minute bars of the latest session; longer periods give daily candles.
        """
        allowed = min(days, max_days)
        daily = allowed > 1
        if daily:
            raw = await self.load(ins.symbol, "1D", allowed)
        else:
            raw = await self.load(ins.symbol, "1", 10)          # 10 days back: skips weekends and most holidays
            if raw:
                day = datetime.fromtimestamp(raw[-1][0], ICT).date()
                raw = _bars([c for c in raw if datetime.fromtimestamp(c[0], ICT).date() == day])
        if not raw:
            return None

        def when(ts: float) -> str:
            t = datetime.fromtimestamp(ts, ICT)
            return t.date().isoformat() if daily else t.isoformat()

        candles = [{"time": when(ts), "open": o, "high": h, "low": l, "close": c, "volume": int(v)}
                   for ts, o, h, l, c, v in raw]
        first_open = candles[0]["open"]
        summary = {"close": candles[-1]["close"], "high": max(c["high"] for c in candles),
                   "low": min(c["low"] for c in candles),
                   "change_pct": round((candles[-1]["close"] / first_open - 1) * 100, 2) if first_open else 0.0,
                   "total_volume": sum(c["volume"] for c in candles)}
        unit = "thousand VND" if ins.kind == "stock" else "points"
        return {"symbol": ins.symbol, "name": ins.name, "kind": ins.kind, "source": "SSI iBoard", "unit": unit,
                "resolution": "1D" if daily else "15m", "days_requested": days, "days_allowed": allowed,
                "limited_by_plan": days > allowed,
                "content": _content(ins.symbol, unit, daily, candles, summary, lang),
                "summary": summary, "candles": candles}


def to_snapshot(h: dict, max_rows: int = 60) -> str:
    """Compact text form for the LLM prompt."""
    rows = [f"{c['time']},{c['open']},{c['high']},{c['low']},{c['close']},{c['volume']}" for c in h["candles"][-max_rows:]]
    return "\n".join([f"HISTORY {h['symbol']} ({h['unit']}, {h['resolution']}): {h['content']}",
                      "time,open,high,low,close,volume", *rows])
