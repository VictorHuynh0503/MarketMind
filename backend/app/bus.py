"""Real-time store.

* Redis mode  : Redis Streams (replay/history, capped) + Hash (latest state) + Pub/Sub-like
                fan-out via XREAD blocking. Uses redis-py asyncio client.
* Memory mode : same interface, zero dependencies — used for tests / quick local dev.
"""
from __future__ import annotations

import asyncio
import json
import time
from collections import deque
from typing import AsyncIterator

from .config import settings
from .models import Tick

STREAM_KEY = "mm:ticks"
LATEST_KEY = "mm:latest"
STREAM_MAXLEN = 20_000


class MemoryBus:
    mode = "memory"

    def __init__(self) -> None:
        self._latest: dict[str, dict] = {}
        self._history: dict[str, deque] = {}
        self._log: deque = deque(maxlen=5000)
        self._seq = 0
        self._cond = asyncio.Condition()

    async def publish(self, tick: Tick) -> None:
        d = tick.to_dict()
        key = f"{tick.source}:{tick.symbol}"
        self._latest[key] = d
        self._history.setdefault(key, deque(maxlen=300)).append((d["ts"], d["price"]))
        async with self._cond:
            self._seq += 1
            self._log.append((self._seq, d))
            self._cond.notify_all()

    async def latest(self) -> list[dict]:
        return list(self._latest.values())

    async def history(self, source: str, symbol: str, n: int = 60) -> list[tuple[float, float]]:
        return list(self._history.get(f"{source}:{symbol}", []))[-n:]

    async def subscribe(self, from_now: bool = True) -> AsyncIterator[dict]:
        last = self._seq if from_now else 0
        while True:
            async with self._cond:
                await self._cond.wait_for(lambda: self._seq > last)
                items = [(s, d) for s, d in self._log if s > last]
            for s, d in items:
                last = s
                yield d

    async def close(self) -> None:
        pass


class RedisBus:
    mode = "redis"

    def __init__(self, url: str) -> None:
        import redis.asyncio as aioredis  # lazy: only needed in redis mode
        self.r = aioredis.from_url(url, decode_responses=True)

    async def publish(self, tick: Tick) -> None:
        d = tick.to_dict()
        key = f"{tick.source}:{tick.symbol}"
        payload = json.dumps(d)
        pipe = self.r.pipeline()
        pipe.hset(LATEST_KEY, key, payload)
        pipe.xadd(STREAM_KEY, {"d": payload}, maxlen=STREAM_MAXLEN, approximate=True)
        # per-symbol rolling price history for sparklines / analysis
        pipe.lpush(f"mm:hist:{key}", f"{d['ts']}:{d['price']}")
        pipe.ltrim(f"mm:hist:{key}", 0, 299)
        await pipe.execute()

    async def latest(self) -> list[dict]:
        raw = await self.r.hgetall(LATEST_KEY)
        return [json.loads(v) for v in raw.values()]

    async def history(self, source: str, symbol: str, n: int = 60) -> list[tuple[float, float]]:
        rows = await self.r.lrange(f"mm:hist:{source}:{symbol}", 0, n - 1)
        out = []
        for r in reversed(rows):
            ts, p = r.split(":", 1)
            out.append((float(ts), float(p)))
        return out

    async def subscribe(self, from_now: bool = True) -> AsyncIterator[dict]:
        last_id = "$" if from_now else "0"
        while True:
            res = await self.r.xread({STREAM_KEY: last_id}, block=5000, count=200)
            for _, entries in res or []:
                for eid, fields in entries:
                    last_id = eid
                    yield json.loads(fields["d"])

    async def close(self) -> None:
        await self.r.aclose()


def make_bus():
    if settings.redis_url:
        return RedisBus(settings.redis_url)
    return MemoryBus()
