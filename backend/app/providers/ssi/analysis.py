"""One ticker against its index: spread, volume per interval, buying/selling per price, unusual activity.

Spread
  futures  price - underlying index, in points (the basis)
  stocks   % change of the stock - % change of VN30, in percentage points
Both sides are compared within the same minute, so a rarely traded contract is not compared to a later index value.
"""
from __future__ import annotations

import asyncio
from datetime import datetime
from statistics import median

from ...models import Instrument
from . import store
from .history import ICT

MINUTE_DAYS = 29            # SSI returns nothing when asked for more than ~30 days of minute candles
NORMAL_SESSIONS = 5         # earlier sessions that define normal volume. Short on purpose: futures volume
                            # moves to a new contract every month, so older sessions are not comparable
VOLUME_X = 2.5              # volume spike: times the normal volume of the same time of day
SPREAD_Z, MOVE_Z = 3.5, 4.0     # robust z-scores (median / MAD)
FLOW_SHARE = 0.75           # one side's share of volume that counts as one-sided
MIN_TRADES = 20             # fewer trades are too few to call one-sided
MAX_PER_TYPE = 8


def _day(ts: float):
    return datetime.fromtimestamp(ts, ICT).date()


def robust_z(values: list[float], floor: float) -> tuple[float, list[float]]:
    """Median and z-scores that outliers do not distort. `floor` is the smallest spread treated as noise."""
    mid = median(values)
    scale = max(1.4826 * median(abs(v - mid) for v in values), floor)
    return mid, [(v - mid) / scale for v in values]


def build_bars(candles: list, bench: list, start: float, bucket: int | None, future: bool) -> list[dict]:
    """Merge candles into bars (bucket=None keeps them as they are) and attach index value and spread."""
    index_at = {c[0]: c[4] for c in bench}

    def base(rows: list) -> float:
        """Close before the period, or the first open when there is nothing earlier."""
        before = [c for c in rows if c[0] < start]
        return before[-1][4] if before else (rows[0][1] if rows else 0.0)

    c0, b0 = base(candles), base(bench)
    bars: dict[float, dict] = {}
    for ts, o, h, l, c, v in candles:
        if ts < start:
            continue
        slot = ts // bucket * bucket if bucket else ts
        b = bars.setdefault(slot, {"ts": slot, "open": o, "high": h, "low": l, "close": c, "volume": 0,
                                   "index": None, "spread": None, "buy": None, "sell": None, "other": None, "trades": 0,
                                   "normal_volume": None, "flags": []})
        b["high"], b["low"], b["close"], b["volume"] = max(b["high"], h), min(b["low"], l), c, b["volume"] + int(v)
        i = index_at.get(ts)
        if i and c0 and b0:
            b["index"] = i
            b["spread"] = round(c - i if future else ((c / c0) - (i / b0)) * 100, 2)
    for b in bars.values():
        t = datetime.fromtimestamp(b["ts"], ICT)
        b["time"] = t.isoformat() if bucket else t.date().isoformat()
        b["price_pct"] = round((b["close"] / c0 - 1) * 100, 2) if c0 else None
        b["index_pct"] = round((b["index"] / b0 - 1) * 100, 2) if b["index"] and b0 else None
    return list(bars.values())


def add_normal_volume(bars: list[dict], candles: list, bucket: int | None) -> None:
    """Normal volume = median of the same time of day (daily bars: of the whole day) over the previous sessions."""
    bucket = bucket or 86400
    by_slot: dict[int, dict] = {}
    for ts, *_, v in candles:
        slots = by_slot.setdefault(int((ts + 7 * 3600) % 86400 // bucket), {})
        slots[_day(ts)] = slots.get(_day(ts), 0) + v
    days = sorted({_day(c[0]) for c in candles})
    for b in bars:
        prev = [d for d in days if d < _day(b["ts"])][-NORMAL_SESSIONS:]
        if len(prev) >= 3:
            slots = by_slot.get(int((b["ts"] + 7 * 3600) % 86400 // bucket), {})
            b["normal_volume"] = int(median(slots.get(d, 0) for d in prev))


def add_flow(bars: list[dict], flow: list[tuple[float, str, int, int]]) -> None:
    by_ts = {b["ts"]: b for b in bars}
    for slot, side, vol, n in flow:
        if b := by_ts.get(slot):
            for s in ("buy", "sell", "other"):
                b[s] = b[s] or 0
            b[side] += vol
            b["trades"] += n


def merge_levels(rows: list[tuple[float, str, int, int]]) -> list[dict]:
    """Volume per price and side, highest price first."""
    out: dict[float, dict] = {}
    for price, side, vol, n in rows:
        lv = out.setdefault(price, {"price": price, "buy": 0, "sell": 0, "other": 0, "trades": 0, "flag": False})
        lv[side] += vol
        lv["trades"] += n
    return sorted(out.values(), key=lambda x: -x["price"])


def _one_sided(buy: int, sell: int) -> tuple[str, float] | None:
    if not buy + sell:
        return None
    side, share = ("buy", buy / (buy + sell)) if buy >= sell else ("sell", sell / (buy + sell))
    return (side, share) if share >= FLOW_SHARE else None


def find_anomalies(bars: list[dict], levels: list[dict], future: bool, live: bool, index_name: str) -> list[dict]:
    """Unusual bars and prices. The bar still being formed (live) is skipped."""
    found: list[dict] = []
    unit = "points" if future else "pp"
    closed = bars[:-1] if live else bars

    def add(kind: str, severity: float, text: str, bar: dict | None = None, price: float | None = None) -> None:
        found.append({"type": kind, "severity": round(severity, 1), "text": text,
                      "ts": bar["ts"] if bar else None, "time": bar["time"] if bar else None, "price": price})

    if closed:
        typical = median(b["volume"] for b in closed)
        for b in closed:
            normal = b["normal_volume"]
            if normal and b["volume"] >= VOLUME_X * normal and b["volume"] >= typical:
                x = b["volume"] / normal
                add("volume", x, f"Volume {b['volume']:,} is {x:.1f}x normal ({normal:,})", b)
            side = _one_sided(b["buy"] or 0, b["sell"] or 0)
            traded = sum(b[s] or 0 for s in ("buy", "sell", "other"))
            # only when (nearly) all trades of the bar are loaded
            if side and b["trades"] >= MIN_TRADES and b["volume"] >= typical and traded >= 0.9 * b["volume"]:
                add("flow", side[1] * 10, f"{side[1]:.0%} of volume was {side[0]}er-initiated", b)

    spreads = [b for b in closed if b["spread"] is not None]
    if len(spreads) >= 10:
        mid, zs = robust_z([b["spread"] for b in spreads], 0.5 if future else 0.1)
        for b, z in zip(spreads, zs):
            if abs(z) >= SPREAD_Z:
                add("spread", abs(z), f"Spread to {index_name} {b['spread']:+.2f} {unit}, usual {mid:+.2f}", b)

    if len(closed) >= 11:
        moves = [(b, (b["close"] / a["close"] - 1) * 100) for a, b in zip(closed, closed[1:]) if a["close"]]
        _, zs = robust_z([m for _, m in moves], 0.03)
        for (b, m), z in zip(moves, zs):
            if abs(z) >= MOVE_Z:
                add("price", abs(z), f"Price moved {m:+.2f}% in one interval", b)

    if len(levels) >= 5:
        busy = sorted(lv["buy"] + lv["sell"] for lv in levels)[int(len(levels) * 0.9)]
        for lv in levels:
            side, total = _one_sided(lv["buy"], lv["sell"]), lv["buy"] + lv["sell"]
            if side and lv["trades"] >= MIN_TRADES and total >= busy:
                lv["flag"] = True
                add("level", side[1] * 10, f"{side[1]:.0%} of {total:,} traded at {lv['price']:g} was {side[0]}er-initiated",
                    price=lv["price"])

    out: list[dict] = []
    for kind in ("spread", "volume", "price", "flow", "level"):
        out += sorted((a for a in found if a["type"] == kind), key=lambda a: -a["severity"])[:MAX_PER_TYPE]
    by_ts = {b["ts"]: b for b in bars}
    for a in out:
        if a["ts"] is not None:
            by_ts[a["ts"]]["flags"].append(a["type"])
    return sorted(out, key=lambda a: -(a["ts"] or 0))


def _summary(bars: list[dict], levels: list[dict], live: bool) -> dict:
    spreads = [b["spread"] for b in bars if b["spread"] is not None]
    # leave out the unfinished bar: its volume is not comparable to a whole normal one
    full = [b for b in (bars[:-1] if live else bars) if b["normal_volume"]]
    normal = sum(b["normal_volume"] for b in full)
    buy, sell = sum(lv["buy"] for lv in levels), sum(lv["sell"] for lv in levels)
    top = max(levels, key=lambda lv: lv["buy"] + lv["sell"] + lv["other"], default=None)
    return {"spread_last": spreads[-1] if spreads else None,
            "spread_median": round(median(spreads), 2) if spreads else None,
            "spread_min": min(spreads, default=None), "spread_max": max(spreads, default=None),
            "volume": sum(b["volume"] for b in bars),
            "volume_vs_normal": round(sum(b["volume"] for b in full) / normal, 2) if normal else None,
            "buy": buy, "sell": sell, "buy_share": round(buy / (buy + sell), 3) if buy + sell else None,
            "top_price": top["price"] if top else None}


async def analyse(provider, ins: Instrument, days: int, bucket_min: int) -> dict | None:
    """days=1: latest session in `bucket_min` bars; up to 7: 15-minute bars; longer: daily bars."""
    future = ins.kind == "future"
    index_name = provider.underlying(ins.symbol) if future else "VN30"
    tape = provider.trades.ensure(ins.symbol, 1.0 if future else 0.001)

    daily = days > 7
    bucket = None if daily else (bucket_min if days == 1 else 15) * 60
    span, resolution = (days + 7, "1D") if daily else (MINUTE_DAYS, "1")
    candles, bench = await asyncio.gather(*(provider.history.load(s, resolution, span, fresh=5)
                                            for s in (ins.symbol, index_name)))
    if not candles:
        return None

    def compute() -> dict:
        last_day = datetime.fromtimestamp(candles[-1][0], ICT).replace(hour=0, minute=0, second=0, microsecond=0)
        day_start = last_day.timestamp()
        start = day_start - (days - 1) * 86400
        day, first_day = last_day.date().isoformat(), _day(start).isoformat()
        bars = build_bars(candles, bench, start, bucket, future)
        add_normal_volume(bars, candles, bucket)
        if bucket:
            add_flow(bars, store.trade_flow(ins.symbol, first_day, bucket))
        levels = merge_levels(store.trade_levels(ins.symbol, day))
        now = datetime.now(ICT)
        live = last_day.date() == now.date() and (now.hour, now.minute) < (14, 45)
        loaded = sum(lv["buy"] + lv["sell"] + lv["other"] for lv in levels)
        session = tape.session_volume if tape.day == day else 0
        progress = min(1.0, loaded / session) if session else 0.0
        return {"symbol": ins.symbol, "name": ins.name, "kind": ins.kind, "source": "SSI iBoard",
                "unit": "points" if future else "thousand VND",
                "index": index_name, "spread_unit": "points" if future else "pp",
                "days": days, "resolution": "1D" if daily else f"{bucket // 60}m", "session": day,
                "live": live, "summary": _summary(bars, levels, live),
                "anomalies": find_anomalies(bars, levels if progress > 0.98 else [], future, live, index_name),
                "bars": bars, "levels": levels, "largest_trades": store.largest_trades(ins.symbol, day),
                "trades": {"loaded_volume": loaded, "session_volume": session or None,
                           "progress": round(progress, 3),
                           "error": tape.error}}

    return await asyncio.to_thread(compute)
