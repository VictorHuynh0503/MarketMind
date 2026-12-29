"""SSI FastConnect Data adapter (raw REST, no SDK).

Docs: https://guide.ssi.com.vn/ssi-products/fastconnect-data/api-specs
Requires a consumer ID/secret created on iBoard (API Service). NOTE: check SSI/HOSE licence
terms before redistributing this data to third-party end users.

Flow:  POST {base}/AccessToken  {consumerID, consumerSecret}  -> data.accessToken
       GET  {base}/Securities?market=HOSE&pageIndex=1&pageSize=100
       GET  {base}/DailyStockPrice?symbol=..&fromDate=dd/MM/yyyy&toDate=dd/MM/yyyy&pageIndex=1&pageSize=1&market=HOSE

SSI's streaming hub (SignalR) gives true ticks; polling REST keeps this dependency-free.
Field names below follow the published specs; verify against your account's response and adjust
`_map_row` if SSI changes them.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta

import httpx

from ...config import settings
from ...models import Instrument, Tick
from ..base import Provider

WATCH = ["VCB", "BID", "CTG", "TCB", "MBB", "FPT", "HPG", "VNM", "VIC", "VHM", "SSI", "MWG", "GAS", "VJC"]


class SSIProvider(Provider):
    name = "ssi"
    kind = "stock"
    poll_interval = 15.0
    description = "SSI FastConnect Data (HOSE/HNX/UPCOM) — requires SSI_CONSUMER_ID/SECRET"

    def __init__(self, symbols: list[str] | None = None) -> None:
        self.symbols = symbols or WATCH
        self._token: str | None = None
        self._token_exp = 0.0
        self._http = httpx.AsyncClient(timeout=15)

    async def _auth(self) -> str:
        if self._token and time.time() < self._token_exp - 60:
            return self._token
        r = await self._http.post(f"{settings.ssi_base_url}/AccessToken", json={
            "consumerID": settings.ssi_consumer_id, "consumerSecret": settings.ssi_consumer_secret})
        r.raise_for_status()
        data = r.json().get("data") or {}
        self._token = data["accessToken"]
        self._token_exp = time.time() + 25 * 60
        return self._token

    async def _get(self, path: str, params: dict) -> dict:
        tok = await self._auth()
        r = await self._http.get(f"{settings.ssi_base_url}/{path}", params=params,
                                 headers={"Authorization": f"Bearer {tok}"})
        r.raise_for_status()
        return r.json()

    async def instruments(self) -> list[Instrument]:
        out: list[Instrument] = []
        for market in ("HOSE", "HNX"):
            j = await self._get("Securities", {"market": market, "pageIndex": 1, "pageSize": 1000})
            for row in j.get("data", []):
                out.append(Instrument(id=f"ssi:{row.get('Symbol')}", symbol=row.get("Symbol", ""),
                                      name=row.get("SymbolEngName") or row.get("SymbolName", ""),
                                      exchange=row.get("Market") or market, sector="", source=self.name))
        return out

    @staticmethod
    def _f(v) -> float:
        try:
            return float(str(v).replace(",", ""))
        except (TypeError, ValueError):
            return 0.0

    def _map_row(self, row: dict) -> Tick:
        close = self._f(row.get("Close") or row.get("ClosePrice"))
        ref = self._f(row.get("RefPrice") or row.get("PriorClosePrice") or close)
        return Tick(source=self.name, symbol=row.get("Symbol", ""), kind="stock", price=close,
                    change=round(close - ref, 2), change_pct=round((close / ref - 1) * 100, 2) if ref else 0.0,
                    volume=self._f(row.get("Volume") or row.get("TotalVol")), ts=time.time(),
                    extra={"high": self._f(row.get("High")), "low": self._f(row.get("Low")),
                           "open": self._f(row.get("Open")), "ref": ref})

    async def fetch(self) -> list[Tick]:
        today = datetime.now()
        frm = (today - timedelta(days=5)).strftime("%d/%m/%Y")
        to = today.strftime("%d/%m/%Y")
        ticks: list[Tick] = []
        for sym in self.symbols:
            j = await self._get("DailyStockPrice", {"symbol": sym, "fromDate": frm, "toDate": to,
                                                    "pageIndex": 1, "pageSize": 1, "market": "HOSE"})
            rows = j.get("data") or []
            if rows:
                ticks.append(self._map_row(rows[0]))
        return ticks
