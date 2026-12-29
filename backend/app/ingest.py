"""Provider runner: polls each adapter, publishes ticks to the bus, isolates failures with back-off."""
from __future__ import annotations

import asyncio
import logging
import time

from .providers.base import Provider

log = logging.getLogger("ingest")


class Ingestor:
    def __init__(self, providers: list[Provider], bus, search) -> None:
        self.providers = providers
        self.bus = bus
        self.search = search
        self.status: dict[str, dict] = {
            p.name: {"name": p.name, "kind": p.kind, "description": p.description, "state": "starting",
                     "last_ok": None, "last_error": None, "errors": 0, "ticks": 0} for p in providers}
        self._tasks: list[asyncio.Task] = []

    async def index_all(self) -> None:
        await self.search.setup()
        for p in self.providers:
            try:
                await self.search.index(await p.instruments())
            except Exception as e:  # noqa: BLE001
                log.warning("indexing %s failed: %s", p.name, e)

    async def poll_once(self, p: Provider) -> int:
        st = self.status[p.name]
        ticks = await p.fetch()
        await p.persist(ticks)
        for t in ticks:
            await self.bus.publish(t)
        st.update(state="ok", last_ok=time.time(), last_error=None, errors=0)
        st["ticks"] += len(ticks)
        return len(ticks)

    async def _loop(self, p: Provider) -> None:
        st = self.status[p.name]
        backoff = p.poll_interval
        while True:
            try:
                await self.poll_once(p)
                backoff = p.poll_interval
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001  — isolate: one bad provider must not stop the others
                st.update(state="degraded", last_error=f"{type(e).__name__}: {e}")
                st["errors"] += 1
                backoff = min(backoff * 2, 300)
                log.warning("provider %s failed (%s); retry in %.0fs", p.name, e, backoff)
            await asyncio.sleep(backoff)

    async def start(self) -> None:
        for p in self.providers:
            for t in await p.restore():
                await self.bus.publish(t)
        await self.index_all()
        # prime so the UI has data on first paint
        for p in self.providers:
            try:
                await self.poll_once(p)
            except Exception as e:  # noqa: BLE001
                self.status[p.name].update(state="degraded", last_error=f"{type(e).__name__}: {e}")
        self._tasks = [asyncio.create_task(self._loop(p)) for p in self.providers]

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
