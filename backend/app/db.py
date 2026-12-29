"""SQLite via stdlib (no ORM). Swap for Postgres in production."""
from __future__ import annotations

import sqlite3
import threading
import time

from .config import settings

_lock = threading.RLock()
_conn: sqlite3.Connection | None = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id TEXT PRIMARY KEY, created_at REAL, is_demo INTEGER DEFAULT 1,
  push_token TEXT, locale TEXT DEFAULT 'en', push_marketing INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS subscriptions(
  user_id TEXT PRIMARY KEY, store TEXT, product_id TEXT, tier TEXT, status TEXT,
  original_tx TEXT UNIQUE, started_at REAL, expires_at REAL, trial_end REAL,
  auto_renew INTEGER DEFAULT 1, grace_until REAL, pending_product TEXT, trial_used INTEGER DEFAULT 0,
  price_label TEXT, updated_at REAL
);
CREATE TABLE IF NOT EXISTS usage(user_id TEXT, day TEXT, messages INTEGER DEFAULT 0, PRIMARY KEY(user_id, day));
CREATE TABLE IF NOT EXISTS notifications(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, kind TEXT, title TEXT, body TEXT,
  deeplink TEXT, send_at REAL, sent_at REAL, dedupe_key TEXT UNIQUE
);
CREATE TABLE IF NOT EXISTS billing_events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT, event TEXT, detail TEXT, ts REAL
);
CREATE TABLE IF NOT EXISTS market_ticks(
  source TEXT, symbol TEXT, kind TEXT, ts REAL, price REAL, change REAL, change_pct REAL, volume REAL,
  extra TEXT, PRIMARY KEY(source, symbol, ts)
);
CREATE TABLE IF NOT EXISTS index_points(
  index_id TEXT, ts REAL, value REAL, volume REAL, PRIMARY KEY(index_id, ts)
);
CREATE TABLE IF NOT EXISTS candles(
  symbol TEXT, resolution TEXT, ts REAL, open REAL, high REAL, low REAL, close REAL, volume REAL,
  PRIMARY KEY(symbol, resolution, ts)
);
CREATE TABLE IF NOT EXISTS market_trades(
  symbol TEXT, day TEXT, acc INTEGER, id TEXT, ts INTEGER, price REAL, vol INTEGER, side TEXT,
  PRIMARY KEY(symbol, day, acc)
) WITHOUT ROWID;
"""


def conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(settings.db_path, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.executescript(SCHEMA)
    return _conn


def reset(path: str | None = None) -> None:
    """Test helper."""
    global _conn
    if _conn:
        _conn.close()
    _conn = None
    if path:
        settings.db_path = path


def q(sql: str, args: tuple = ()) -> list[sqlite3.Row]:
    with _lock:
        cur = conn().execute(sql, args)
        rows = cur.fetchall()
        conn().commit()
        return rows


def many(sql: str, rows: list[tuple]) -> None:
    with _lock, conn() as c:      # one transaction
        c.executemany(sql, rows)


def one(sql: str, args: tuple = ()) -> sqlite3.Row | None:
    rows = q(sql, args)
    return rows[0] if rows else None


def log_event(user_id: str, event: str, detail: str = "") -> None:
    q("INSERT INTO billing_events(user_id,event,detail,ts) VALUES(?,?,?,?)", (user_id, event, detail, time.time()))
