import asyncio
import copy
import json
import tempfile
import time

import httpx
import pytest

from test_core import client, demo  # noqa: F401  (sets test env vars before the app is imported)

from app import db
from app.billing import service as billing
from app.main import S
from app.models import Instrument
from app.providers.ssi import IBoardProvider, history, store

ACB = {"stockSymbol": "ACB", "companyNameVi": "Ngân hàng Á Châu", "exchange": "hose", "refPrice": 18550,
       "matchedPrice": 18450, "priceChange": -100, "priceChangePercent": -0.54, "nmTotalTradedQty": 2131700,
       "best1Bid": 18450, "best1Offer": 18500, "session": "LO"}
AAA = {"stockSymbol": "AAA", "companyNameVi": "Nhựa An Phát Xanh", "exchange": "hose", "refPrice": 7000,
       "matchedPrice": 0, "priceChange": -7000, "priceChangePercent": -100, "nmTotalTradedQty": 0, "session": "LO"}
FUT = {"stockSymbol": "41I1H1000", "companyNameVi": "HĐTL VN30", "refPrice": 1646.7, "matchedPrice": 1660.1,
       "priceChange": 13.4, "priceChangePercent": 0.81, "nmTotalTradedQty": 208643, "underlyingSymbol": "VN30"}
STOCKS_VN30 = [ACB]
INDEX = {"indexValue": 1651.24, "prevIndexValue": 1646.54, "time": 1798524380078, "change": 4.7,
         "changePercent": 0.29, "totalQtty": 106303587, "advances": 17, "declines": 11, "nochanges": 2,
         "history": [{"indexValue": 1638.45, "time": 1798510505079, "vol": 7312410},
                     {"indexValue": 1644.82, "time": 1798510570078, "vol": 114487}]}
CATALOG = {s: Instrument(s, s, s, "HOSE", "", "iboard") for s in ("FPT", "VND", "GAS")}


class Api:
    """Fake SSI."""
    def __init__(self):
        self.vn30, self.vn100 = [copy.deepcopy(ACB)], [copy.deepcopy(AAA), copy.deepcopy(ACB)]
        self.version, self.down, self.chart_calls = 1, (), 0

    def __call__(self, req: httpx.Request) -> httpx.Response:
        path = req.url.path
        if any(d in path for d in self.down):
            return httpx.Response(500)
        if "charts/history" in path:
            self.chart_calls += 1
            now = int(time.time())
            step = 86400 if req.url.params["resolution"] == "1D" else 60
            t = [now - 2 * step, now - step, now]
            data = {"t": t, "o": [10, 11, 12], "h": [11, 12, 13], "l": [9, 10, 11], "c": [11, 12, 12.5],
                    "v": [100, 200, 300], "s": "ok"}
            return httpx.Response(200, json={"code": "SUCCESS", "data": data})
        etag = f'W/"{self.version}"'
        if req.headers.get("if-none-match") == etag:
            return httpx.Response(304)
        data = (self.vn30 if path.endswith("group/VN30") else self.vn100 if path.endswith("group/VN100")
                else [FUT] if path.endswith("/vnf") else INDEX)
        return httpx.Response(200, json={"code": "SUCCESS", "data": data}, headers={"etag": etag})


@pytest.fixture()
def api():
    db.reset(tempfile.mktemp(suffix=".db"))
    return Api()


@pytest.fixture()
def live(client, api):  # noqa: F811
    """The app running on the fake SSI."""
    p = IBoardProvider(httpx.MockTransport(api))
    S.ingestor.providers, S.bus._latest = [p], {}
    S.ingestor.status["iboard"] = {"ticks": 0}
    asyncio.run(S.ingestor.poll_once(p))
    return client


def ask(c, headers, message, hist=()):
    text = c.post("/api/chat", json={"message": message, "history": list(hist)}, headers=headers).text
    events = [b.split("\ndata: ", 1) for b in text.strip().split("\n\n")]
    return [(e.removeprefix("event: "), json.loads(d)) for e, d in events]


def test_maps_all_feeds_and_emits_only_changes(api):
    async def run():
        p = IBoardProvider(httpx.MockTransport(api))
        first = {t.symbol: t for t in await p.fetch()}
        assert set(first) == {"ACB", "AAA", "41I1H1000", "VNINDEX", "VN30", "VN100"}
        assert first["ACB"].price == 18.45 and first["ACB"].extra["groups"] == ["VN30", "VN100"]
        assert first["AAA"].price == 7.0 and first["AAA"].change_pct == 0       # no match yet => reference price
        assert first["41I1H1000"].kind == "future" and first["41I1H1000"].price == 1660.1    # points, not VND
        assert await p.fetch() == []
        api.vn30[0]["matchedPrice"] = api.vn100[1]["matchedPrice"] = 18500
        api.version = 2
        assert [t.symbol for t in await p.fetch()] == ["ACB"]
    asyncio.run(run())


def test_one_broken_feed_does_not_stop_the_others(api):
    async def run():
        api.down = ("/vnf",)
        assert "ACB" in {t.symbol for t in await IBoardProvider(httpx.MockTransport(api)).fetch()}
        api.down = ("/",)
        with pytest.raises(httpx.HTTPStatusError):
            await IBoardProvider(httpx.MockTransport(api)).fetch()
    asyncio.run(run())


def test_persists_and_restores(api):
    async def run():
        p = IBoardProvider(httpx.MockTransport(api))
        ticks = await p.fetch()
        await p.persist(ticks)
        assert {(t.symbol, t.price) for t in store.latest("iboard")} == {(t.symbol, t.price) for t in ticks}
    asyncio.run(run())
    assert [x["value"] for x in store.index_session("VN100")] == [1638.45, 1644.82]


@pytest.mark.parametrize("q,expected", [
    ("FPT history", ("FPT", 30)),
    ("Show fpt price and volume for the last 2 weeks", ("FPT", 14)),
    ("Lịch sử giá GAS 10 ngày qua", ("GAS", 10)),
    ("FPT tháng qua", ("FPT", 30)),
    ("history in VND for FPT", ("FPT", 30)),
    ("VND history", ("VND", 30)),
    ("How is FPT doing right now?", None),
    ("market history", None),
])
def test_detects_history_questions(q, expected):
    assert history.detect(q, [], CATALOG) == expected


def test_ticker_can_come_from_an_earlier_question():
    assert history.detect("and the last 7 days?", ["How is GAS?", "and FPT?"], CATALOG) == ("FPT", 7)


def test_free_plan_gets_one_day_and_pro_gets_daily_candles(live, api):
    uid, h = demo(live)
    j = live.get("/api/history/acb?days=30", headers=h).json()
    assert j["resolution"] == "15m" and j["limited_by_plan"] and sum(c["volume"] for c in j["candles"]) == 600
    billing.purchase(uid, "apple", "mock:marketmind.pro.monthly:h1", "marketmind.pro.monthly")
    j = live.get("/api/history/ACB?days=30", headers=h).json()
    assert j["resolution"] == "1D" and not j["limited_by_plan"] and len(j["candles"]) == 3
    assert j["candles"][-1]["close"] == 12.5 and j["candles"][-1]["volume"] == 300
    assert "ACB" in j["content"] and j["summary"]["change_pct"] == 25.0
    assert live.get("/api/history/NOPE", headers=h).status_code == 404


def test_history_uses_stored_candles_when_ssi_is_down(live, api):
    _, h = demo(live)
    assert live.get("/api/history/ACB", headers=h).status_code == 200
    calls = api.chart_calls
    assert live.get("/api/history/ACB", headers=h).status_code == 200 and api.chart_calls == calls     # fresh: no call
    S.ingestor.providers[0].history._fetched.clear()
    api.down = ("charts",)
    assert len(live.get("/api/history/ACB", headers=h).json()["candles"]) >= 1
    assert live.get("/api/history/AAA", headers=h).status_code == 503                                  # nothing stored


def test_chat_returns_history_json(live):
    _, h = demo(live)
    ev = dict(ask(live, h, "Show ACB history"))
    assert ev["history"]["symbol"] == "ACB" and {"close", "volume"} <= set(ev["history"]["candles"][0])
    assert "HISTORY ACB" in ev["meta"]["snapshot"]
    text = "".join(d for e, d in ask(live, h, "Lịch sử giá ACB") if e == "token")
    assert "ACB từ" in text                                            # LLM offline => summary in the user's language
    assert "history" not in dict(ask(live, h, "How is ACB now?"))


def test_free_board_prefers_vn30_and_includes_futures(live):
    _, h = demo(live)
    ticks = live.get("/api/snapshot", headers=h).json()["ticks"]
    assert {t["kind"] for t in ticks} == {"stock", "index", "future"}
    assert len(live.get("/api/index/VNINDEX", headers=h).json()["points"]) == 2
