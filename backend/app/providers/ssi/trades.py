"""Every matched trade of one ticker, with its side (who crossed the spread: buyer or seller).

SSI serves only the current session, newest first, at most 100 trades per call; `lastId` returns the trades
before that id. Two things to know:

* SSI answers from several servers that give the same trade different ids. `accumulatedVol` (the session's volume
  including this trade) is the same everywhere, so it identifies a trade.
* It also shows exactly what is missing: each trade starts where the previous one ended. Loaded volume is kept as
  runs (lo, hi]; a hole between two runs is a gap to fill. This is also how loading resumes after a restart.

Requests are paced, because SSI answers 429 to bulk loading and the live board uses the same host. A busy futures
contract needs over 1,000 calls (a few minutes) for a full day. Loading stops when nobody looks at the ticker.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime

import httpx

from . import store
from .client import IBoardClient
from .endpoints import trades as trades_url
from .history import ICT

log = logging.getLogger("ssi")

INTERVAL_S = 0.2         # time between requests, for all tickers together
PAUSE_S = 30             # wait after a 429
REFRESH_S = 4            # look for new trades this often
IDLE_S = 180             # stop when the ticker was not requested for this long (background tabs poll once a minute)
SIDES = {"bu": "buy", "sd": "sell"}
# Ids start with the insert time (hex). When the next page does not connect, retry: seconds to add to the oldest known
# id, None = the id itself. When over 100 trades share a second (the opening), often only the server that issued the id
# can continue from it, and each request reaches a random server. Hence the many tries.
CURSORS = (None, None, 1, None, None, 5, None, 20) * 5

Run = tuple[int, int, str]       # lo, hi, id of the oldest trade


def id_time(trade_id: str) -> int:
    return int(trade_id[:8], 16)


def id_at(ts: float) -> str:
    return f"{int(ts):08x}" + "0" * 16


def merge_runs(runs: list[Run]) -> list[Run]:
    """Join touching or overlapping runs; newest first."""
    out: list[Run] = []
    for lo, hi, oldest in sorted(runs, key=lambda r: (-r[1], r[0])):
        if out and hi >= out[-1][0]:
            if lo < out[-1][0]:
                out[-1] = (lo, out[-1][1], oldest)
        else:
            out.append((lo, hi, oldest))
    return out


@dataclass
class TapeState:
    day: str = ""                                             # ISO date of the session
    runs: list[Run] = field(default_factory=list)
    attempts: dict[int, int] = field(default_factory=dict)    # gap -> tries
    head_at: float = 0.0
    wanted: float = 0.0
    task: asyncio.Task | None = None
    error: str | None = None

    @property
    def session_volume(self) -> int:
        return self.runs[0][1] if self.runs else 0

    @property
    def loaded_volume(self) -> int:
        return sum(hi - lo for lo, hi, _ in self.runs)

    def gap(self) -> Run | None:
        """The run whose older neighbour is missing, newest first."""
        return next((r for r in self.runs if r[0] > 0 and self.attempts.get(r[0], 0) < len(CURSORS)), None)


class TradeTape:
    def __init__(self, client: IBoardClient, interval: float = INTERVAL_S) -> None:
        self._client = client
        self._interval = interval
        self._lock = asyncio.Lock()
        self._next = 0.0
        self._states: dict[str, TapeState] = {}

    def ensure(self, symbol: str, scale: float) -> TapeState:
        """Load and follow a ticker in the background. `scale` converts SSI prices to app prices."""
        st = self._states.setdefault(symbol, TapeState())
        st.wanted = time.time()
        if st.task is None or st.task.done():
            st.task = asyncio.create_task(self._run(symbol, scale, st))
        return st

    async def _run(self, symbol: str, scale: float, st: TapeState) -> None:
        while time.time() - st.wanted < IDLE_S:
            try:
                if not await self.step(symbol, scale, st):
                    await asyncio.sleep(0.5)
                st.error = None
            except Exception as e:  # noqa: BLE001  — keep going: whatever is missing stays a gap
                limited = isinstance(e, httpx.HTTPStatusError) and e.response.status_code == 429
                st.error = "SSI is limiting requests, waiting" if limited else f"{type(e).__name__}: {e}"
                log.warning("trades of %s: %s", symbol, st.error)
                await asyncio.sleep(PAUSE_S if limited else 5)

    async def _page(self, symbol: str, last_id: str | None) -> list[dict]:
        async with self._lock:
            await asyncio.sleep(max(0.0, self._next - time.time()))
            self._next = time.time() + self._interval
            try:
                return (await self._client.get(trades_url(symbol, last_id), cache=False)).get("items") or []
            except httpx.HTTPStatusError as e:
                if e.response.status_code == 429:
                    self._next = time.time() + PAUSE_S       # every ticker waits
                raise

    async def step(self, symbol: str, scale: float, st: TapeState) -> bool:
        """At most one request: new trades when due, otherwise the newest gap. False = nothing to do."""
        if time.time() - st.head_at >= REFRESH_S:
            st.head_at = time.time()
            await self._add(symbol, scale, st, await self._page(symbol, None))
            return True
        gap = st.gap()
        if not gap:
            return False
        lo, _, oldest = gap
        shift = CURSORS[st.attempts.get(lo, 0)]
        page = await self._page(symbol, oldest if shift is None else id_at(id_time(oldest) + shift))
        await self._add(symbol, scale, st, page)
        if any(r[0] == lo for r in st.runs):                 # still not connected
            st.attempts[lo] = st.attempts.get(lo, 0) + 1
        return True

    async def _add(self, symbol: str, scale: float, st: TapeState, page: list[dict]) -> None:
        if not page:
            return
        midnight = datetime.fromtimestamp(id_time(page[0]["_id"]), ICT).replace(hour=0, minute=0, second=0, microsecond=0)
        day = midnight.date().isoformat()
        if day != st.day:
            stored = await asyncio.to_thread(store.trade_runs, symbol, day)
            st.day, st.runs, st.attempts = day, merge_runs(stored), {}
        rows = []
        for x in page:
            h, m, s = map(int, x["time"].split(":"))
            rows.append((symbol, day, int(x["accumulatedVol"]), x["_id"], int(midnight.timestamp()) + h * 3600 + m * 60 + s,
                         round(x["price"] * scale, 3), int(x["vol"]), SIDES.get(x.get("side"), "other")))
        await asyncio.to_thread(store.save_trades, rows)
        st.runs = merge_runs(st.runs + [(r[2] - r[6], r[2], r[3]) for r in rows])
