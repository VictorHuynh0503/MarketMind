"""Live quotes from the SSI iBoard web API, no credentials needed.

SSI/HOSE licence terms apply before showing the data to third parties.
Stocks are quoted in VND; the app uses thousands of VND, so their prices are divided by 1000.
Futures and indices are in index points and are kept as they are.
"""
from __future__ import annotations

import asyncio
import logging
import time

import httpx

from ...config import settings
from ...models import Instrument, Tick
from ..base import Provider
from ..simulated import SECTORS
from . import endpoints, store
from .client import IBoardClient
from .history import TickerHistory
from .trades import TradeTape

log = logging.getLogger("ssi")

URLS = {**{f"group:{k}": u for k, u in endpoints.STOCK_GROUPS.items()},
        **{f"index:{k}": u for k, u in endpoints.INDICES.items()},
        "futures": endpoints.DERIVATIVES}


def _underlying(row: dict) -> str:
    """Index a futures contract follows. SSI writes VN100 as "V100" here."""
    u = row.get("underlyingSymbol") or ""
    u = "VN100" if u == "V100" else u
    return u if u in endpoints.INDICES else "VN30"


def _k(v) -> float:
    """VND -> thousands of VND."""
    return round(float(v or 0) / 1000, 3)


def _f(v) -> float:
    return float(v or 0)


class IBoardProvider(Provider):
    name = "iboard"
    kind = "stock"
    poll_interval = settings.iboard_poll_s
    description = "SSI iBoard: VN30/VN100 stocks, indices and index futures (real quotes)"

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.client = IBoardClient(transport)
        self.history = TickerHistory(self.client)
        self.trades = TradeTape(self.client)
        self.catalog: dict[str, Instrument] = {}                 # every known symbol
        self._data: dict[str, dict | list] = {}                  # last good response per feed
        self._seen: dict[str, tuple] = {}                        # symbol -> last emitted values
        self._points: list[tuple[str, float, float, float]] = []

    async def _refresh(self) -> None:
        """Load every feed. One failing feed keeps its previous data; only a total failure raises."""
        results = await asyncio.gather(*(self.client.get(u) for u in URLS.values()), return_exceptions=True)
        errors = []
        for feed, res in zip(URLS, results):
            if isinstance(res, Exception):
                errors.append(res)
                log.warning("iBoard feed %s failed: %s", feed, res)
            elif isinstance(res, BaseException):
                raise res
            else:
                self._data[feed] = res
        if len(errors) == len(URLS):
            raise errors[0]
        self._build_catalog()

    def _stocks(self) -> dict[str, tuple[dict, list[str]]]:
        """symbol -> (row, groups it belongs to)"""
        out: dict[str, tuple[dict, list[str]]] = {}
        for g in endpoints.STOCK_GROUPS:
            for r in self._data.get(f"group:{g}", []):
                groups = out[r["stockSymbol"]][1] if r["stockSymbol"] in out else []
                out[r["stockSymbol"]] = (r, groups + [g])
        return out

    def _build_catalog(self) -> None:
        def add(symbol: str, name: str, exchange: str, kind: str) -> None:
            self.catalog[symbol] = Instrument(id=f"{self.name}:{symbol}", symbol=symbol, name=name,
                                              exchange=exchange.upper(), sector=SECTORS.get(symbol, ""),
                                              source=self.name, kind=kind)
        for sym, (r, _) in self._stocks().items():
            add(sym, r.get("companyNameVi") or r.get("companyNameEn") or "", r.get("exchange") or "", "stock")
        for r in self._data.get("futures", []):
            add(r["stockSymbol"], r.get("companyNameVi") or "", "HNX", "future")
        for i in endpoints.INDICES:
            add(i, f"{i} Index", "HOSE", "index")

    def underlying(self, future: str) -> str:
        return _underlying(next((r for r in self._data.get("futures", []) if r["stockSymbol"] == future), {}))

    async def instruments(self) -> list[Instrument]:
        await self._refresh()
        return list(self.catalog.values())

    def _quote(self, r: dict, kind: str, now: float, price, extra: dict) -> Tick:
        # matchedPrice is empty before the first match of the day: show the reference price until then
        matched = r.get("matchedPrice")
        return Tick(source=self.name, symbol=r["stockSymbol"], kind=kind,
                    price=price(matched or r.get("refPrice")),
                    change=price(r.get("priceChange")) if matched else 0.0,
                    change_pct=_f(r.get("priceChangePercent")) if matched else 0.0,
                    volume=_f(r.get("nmTotalTradedQty")), ts=now,
                    extra={**extra, "ref": price(r.get("refPrice")), "ceiling": price(r.get("ceiling")),
                           "floor": price(r.get("floor")), "open": price(r.get("openPrice")),
                           "high": price(r.get("highest")), "low": price(r.get("lowest")),
                           "bid": price(r.get("best1Bid")), "bid_vol": r.get("best1BidVol") or 0,
                           "ask": price(r.get("best1Offer")), "ask_vol": r.get("best1OfferVol") or 0,
                           "foreign_buy": r.get("buyForeignQtty") or 0, "foreign_sell": r.get("sellForeignQtty") or 0})

    def _index(self, index_id: str, d: dict, session: str) -> Tick:
        return Tick(source=self.name, symbol=index_id, kind="index", price=_f(d["indexValue"]),
                    change=_f(d.get("change")), change_pct=_f(d.get("changePercent")),
                    volume=_f(d.get("totalQtty")), ts=d["time"] / 1000,
                    extra={"ref": d.get("prevIndexValue"), "high": d.get("chartHigh"), "low": d.get("chartLow"),
                           "advances": d.get("advances"), "declines": d.get("declines"),
                           "unchanged": d.get("nochanges"), "session": session})

    async def fetch(self) -> list[Tick]:
        """Only ticks whose values changed since the previous call."""
        await self._refresh()
        now = time.time()
        stocks = self._stocks()
        session = next((r["session"] for r, _ in stocks.values() if r.get("session")), "")
        indices = {i: self._data[f"index:{i}"] for i in endpoints.INDICES if f"index:{i}" in self._data}
        self._points = [(i, h["time"] / 1000, _f(h["indexValue"]), _f(h.get("vol")))
                        for i, d in indices.items() for h in d.get("history") or []]

        ticks = [self._index(i, d, session) for i, d in indices.items()]
        ticks += [self._quote(r, "stock", now, _k, {"sector": SECTORS.get(s, ""), "groups": groups})
                  for s, (r, groups) in stocks.items()]
        ticks += [self._quote(r, "future", now, _f, {"underlying": _underlying(r),
                                                     "maturity": r.get("maturityDate"),
                                                     "open_interest": r.get("openInterest") or 0})
                  for r in self._data.get("futures", [])]
        changed = []
        for t in ticks:
            sig = (t.price, t.change, t.change_pct, t.volume, tuple(t.extra.values()))
            if self._seen.get(t.symbol) != sig:
                self._seen[t.symbol] = sig
                changed.append(t)
        return changed

    async def persist(self, ticks: list[Tick]) -> None:
        if ticks:
            await asyncio.to_thread(store.save, ticks, self._points)

    async def restore(self) -> list[Tick]:
        store.prune(settings.market_retention_days)
        return store.latest(self.name)
