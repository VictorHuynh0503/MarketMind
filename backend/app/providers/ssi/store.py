"""SSI data in SQLite (same file as the rest of the app; tables are created in db.py)."""
from __future__ import annotations

import json
import time

from ... import db
from ...models import Tick

Candle = tuple[float, float, float, float, float, float]      # ts, open, high, low, close, volume


def save(ticks: list[Tick], index_points: list[tuple[str, float, float, float]] = ()) -> None:
    """Store ticks (last value per symbol and minute) and (index_id, ts, value, volume) points."""
    db.many("INSERT OR REPLACE INTO market_ticks(source,symbol,kind,ts,price,change,change_pct,volume,extra) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            [(t.source, t.symbol, t.kind, t.ts // 60 * 60, t.price, t.change, t.change_pct, t.volume,
              json.dumps(t.extra, ensure_ascii=False)) for t in ticks])
    db.many("INSERT OR REPLACE INTO index_points(index_id,ts,value,volume) VALUES(?,?,?,?)", list(index_points))


def latest(source: str) -> list[Tick]:
    """Last stored tick of every symbol, used to repopulate the board after a restart."""
    rows = db.q("SELECT t.* FROM market_ticks t JOIN (SELECT symbol, MAX(ts) AS ts FROM market_ticks "
                "WHERE source=? GROUP BY symbol) m ON m.symbol=t.symbol AND m.ts=t.ts WHERE t.source=?",
                (source, source))
    return [Tick(source=r["source"], symbol=r["symbol"], kind=r["kind"], price=r["price"], change=r["change"],
                 change_pct=r["change_pct"], volume=r["volume"], ts=r["ts"], extra=json.loads(r["extra"]))
            for r in rows]


def history(source: str, symbol: str, n: int) -> list[tuple[float, float]]:
    rows = db.q("SELECT ts, price FROM market_ticks WHERE source=? AND symbol=? ORDER BY ts DESC LIMIT ?",
                (source, symbol, n))
    return [(r["ts"], r["price"]) for r in reversed(rows)]


def index_session(index_id: str) -> list[dict]:
    """Intraday points of the most recent stored trading day."""
    rows = db.q("SELECT ts, value, volume FROM index_points WHERE index_id=? AND ts >= "
                "(SELECT MAX(ts) FROM index_points WHERE index_id=?) - 43200 ORDER BY ts", (index_id, index_id))
    return [dict(r) for r in rows]


def save_candles(symbol: str, resolution: str, candles: list[Candle]) -> None:
    db.many("INSERT OR REPLACE INTO candles(symbol,resolution,ts,open,high,low,close,volume) VALUES(?,?,?,?,?,?,?,?)",
            [(symbol, resolution, *c) for c in candles])


def candles(symbol: str, resolution: str, since: float) -> list[Candle]:
    rows = db.q("SELECT ts,open,high,low,close,volume FROM candles WHERE symbol=? AND resolution=? AND ts>=? "
                "ORDER BY ts", (symbol, resolution, since))
    return [tuple(r) for r in rows]


def save_trades(rows: list[tuple]) -> None:
    """rows: (symbol, day, accumulated volume, id, ts, price, vol, side)."""
    db.many("INSERT OR REPLACE INTO market_trades(symbol,day,acc,id,ts,price,vol,side) VALUES(?,?,?,?,?,?,?,?)", rows)


def trade_runs(symbol: str, day: str) -> list[tuple[int, int, str]]:
    """(volume before, volume after, id) of every stored trade."""
    return [tuple(r) for r in db.q("SELECT acc-vol, acc, id FROM market_trades WHERE symbol=? AND day=?", (symbol, day))]


def trade_flow(symbol: str, since_day: str, bucket: int) -> list[tuple[int, str, int, int]]:
    """(bucket start, side, volume, number of trades)"""
    return [tuple(r) for r in db.q("SELECT ts/?*?, side, SUM(vol), COUNT(*) FROM market_trades WHERE symbol=? AND day>=? "
                                   "GROUP BY 1, 2", (bucket, bucket, symbol, since_day))]


def trade_levels(symbol: str, day: str) -> list[tuple[float, str, int, int]]:
    """(price, side, volume, number of trades)"""
    return [tuple(r) for r in db.q("SELECT price, side, SUM(vol), COUNT(*) FROM market_trades WHERE symbol=? AND day=? "
                                   "GROUP BY 1, 2", (symbol, day))]


def largest_trades(symbol: str, day: str, n: int = 8) -> list[dict]:
    return [dict(r) for r in db.q("SELECT ts, price, vol, side FROM market_trades WHERE symbol=? AND day=? "
                                  "ORDER BY vol DESC, ts DESC LIMIT ?", (symbol, day, n))]


def prune(days: int) -> None:
    """Daily candles are kept forever; everything intraday expires."""
    cutoff = time.time() - days * 86400
    db.q("DELETE FROM market_ticks WHERE ts < ?", (cutoff,))
    db.q("DELETE FROM index_points WHERE ts < ?", (cutoff,))
    db.q("DELETE FROM candles WHERE resolution='1' AND ts < ?", (cutoff,))
    db.q("DELETE FROM market_trades WHERE ts < ?", (cutoff,))
