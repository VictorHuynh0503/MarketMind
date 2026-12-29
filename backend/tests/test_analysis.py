import asyncio
import random
import tempfile
from datetime import datetime, timedelta

import httpx
import pytest

from test_core import client, demo  # noqa: F401  (sets test env vars before the app is imported)
from test_iboard import FUT, INDEX, STOCKS_VN30

from app import db
from app.main import S
from app.providers.ssi import IBoardProvider, analysis, store
from app.providers.ssi.history import ICT
from app.providers.ssi.trades import TapeState, TradeTape, id_at, id_time, merge_runs

YESTERDAY = (datetime.now(ICT) - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
OPEN = int(YESTERDAY.timestamp()) + 9 * 3600 + 15 * 60


class Api:
    """Fake SSI with a trade tape that pages like the real one."""
    def __init__(self, n=950, every=3, pick=None):
        self.calls, self.fail_after = 0, None
        self.pick = pick or (lambda: (self.calls % 2, 2))       # server number, seconds of delay per server number
        self.trades = [self.trade(i, OPEN + i * every) for i in range(n)]

    @staticmethod
    def trade(i, ts):
        return {"ts": ts, "i": i, "price": 1650 + (i % 5) / 10, "vol": 1 + i % 3, "side": ("bu", "sd", "bu", None)[i % 4],
                "time": datetime.fromtimestamp(ts, ICT).strftime("%H:%M:%S")}

    @property
    def volume(self):
        return sum(t["vol"] for t in self.trades)

    def __call__(self, req: httpx.Request) -> httpx.Response:
        path, q = req.url.path, req.url.params
        if "le-table" in path:
            self.calls += 1
            if self.fail_after is not None and self.calls > self.fail_after:
                return httpx.Response(500)
            # two servers take turns; each has its own ids and stores trades with its own delay
            (server, delay), acc, rows = self.pick(), 0, []
            for t in self.trades:
                acc += t["vol"]
                rows.append({**t, "accumulatedVol": acc, "_id": f"{t['ts'] + server * delay:08x}{9 - server}{t['i']:015x}"})
            data = {"items": [t for t in reversed(rows) if not q.get("lastId") or t["_id"] < q["lastId"]][:100]}
        elif "charts/history" in path:
            level = 1650 if q["symbol"] == "VN30" else 1655
            ts = [OPEN - d * 86400 + m * 60 for d in range(6, -1, -1) for m in range(60)]
            data = {k: [level] * len(ts) for k in "ohlc"} | {"t": ts, "v": [10] * len(ts)}
            if q["symbol"] != "VN30":
                data["v"][-30], data["c"] = 500, [level] * (len(ts) - 20) + [level + 9] + [level] * 19
        else:
            data = (STOCKS_VN30 if "/stock/group/" in path else [FUT] if path.endswith("/vnf") else INDEX)
        return httpx.Response(200, json={"code": "SUCCESS", "data": data})


@pytest.fixture()
def api():
    db.reset(tempfile.mktemp(suffix=".db"))
    return Api()


def tape_for(api):
    return TradeTape(IBoardProvider(httpx.MockTransport(api)).client, interval=0)


async def load(tape, st):
    st.head_at = 0
    while await tape.step("X", 1.0, st):
        pass


def stored_volume():
    return sum(r[2] for r in store.trade_levels("X", YESTERDAY.date().isoformat()))


def test_trade_ids_carry_time():
    assert id_time(id_at(OPEN)) == OPEN


def test_runs_merge_and_show_gaps():
    runs = merge_runs([(0, 5, "a"), (5, 9, "b"), (20, 30, "c"), (25, 40, "d")])
    assert runs == [(20, 40, "c"), (0, 9, "a")]
    assert TapeState(runs=runs).gap() == (20, 40, "c")


def test_tape_loads_every_trade_once_and_resumes(api):
    async def run():
        st = TapeState()
        await load(tape_for(api), st)
        assert stored_volume() == api.volume == st.session_volume
        first = api.calls
        api.trades += [api.trade(5000 + i, OPEN + 2850 + i) for i in range(150)]
        await load(tape_for(api), TapeState())                   # e.g. after a restart: only the new trades
        assert stored_volume() == api.volume and api.calls - first <= 5
    asyncio.run(run())


def test_tape_loads_a_crowded_opening_second_from_random_servers(api):
    rnd = random.Random(1)
    api = Api(n=450, every=0, pick=lambda: (rnd.randrange(5), 0))
    asyncio.run(load(tape_for(api), TapeState()))
    assert stored_volume() == api.volume


def test_tape_recovers_after_an_error(api):
    async def run():
        tape, st = tape_for(api), TapeState()
        api.fail_after = 4
        with pytest.raises(httpx.HTTPStatusError):
            await load(tape, st)
        assert stored_volume() < api.volume
        api.fail_after = None
        await load(tape, st)
        assert stored_volume() == api.volume
    asyncio.run(run())


def test_future_spread_is_in_points_and_stock_spread_is_relative():
    bench = [(0, 100, 100, 100, 100, 0), (60, 100, 102, 100, 102, 0)]
    mine = [(0, 50, 50, 50, 50, 1), (60, 50, 52, 50, 52, 1), (120, 52, 52, 52, 52, 1)]
    fut = analysis.build_bars(mine, bench, 60, 60, future=True)
    assert fut[0]["spread"] == -50 and fut[1]["spread"] is None          # no index value in that minute
    assert analysis.build_bars(mine, bench, 60, 60, future=False)[0]["spread"] == 2.0       # +4% vs +2%


def test_quiet_session_has_no_anomalies():
    candles = [(OPEN + i * 60, 10, 10, 10, 10, 5) for i in range(60)]
    bars = analysis.build_bars(candles, candles, OPEN, 300, future=True)
    assert analysis.find_anomalies(bars, [], True, False, "VN30") == []


def test_daily_volume_adapts_after_a_futures_rollover():
    volumes = [100] * 8 + [5000] * 8
    candles = [(i * 86400, 10, 10, 10, 10, v) for i, v in enumerate(volumes)]
    bars = analysis.build_bars(candles, [], 5 * 86400, None, future=True)
    analysis.add_normal_volume(bars, candles, None)
    spikes = [a["ts"] // 86400 for a in analysis.find_anomalies(bars, [], True, False, "VN30")]
    assert spikes == [10, 9, 8]                     # the switch itself, not every day after it


def test_vn100_futures_use_vn100():
    p = IBoardProvider()
    p._data["futures"] = [{"stockSymbol": "A", "underlyingSymbol": "V100"}, {"stockSymbol": "B", "underlyingSymbol": "VN30"}]
    assert [p.underlying(s) for s in "AB"] == ["VN100", "VN30"]


def test_one_sided_price_level_is_flagged():
    rows = [(10 + i / 10, "buy", 10, 1) for i in range(9)] + [(10 + i / 10, "sell", 10, 1) for i in range(9)]
    levels = analysis.merge_levels(rows + [(12.0, "sell", 900, 30), (12.0, "buy", 100, 3), (12.1, "buy", 990, 2)])
    found = analysis.find_anomalies([], levels, True, False, "VN30")
    assert [(a["type"], a["price"]) for a in found] == [("level", 12.0)] and "90%" in found[0]["text"]


def test_analysis_endpoint(client, api):  # noqa: F811
    p = IBoardProvider(httpx.MockTransport(api))
    S.ingestor.providers = [p]
    asyncio.run(p.instruments())

    async def load_trades():
        st = TapeState()
        while await TradeTape(p.client, interval=0).step("41I1H1000", 1.0, st):
            pass
    asyncio.run(load_trades())
    _, h = demo(client)
    j = client.get("/api/analysis/41i1h1000?bucket=1", headers=h).json()
    assert j["index"] == "VN30" and j["summary"]["spread_median"] == 5 and len(j["bars"]) == 60
    assert {"volume", "spread", "price"} <= {a["type"] for a in j["anomalies"]}
    assert j["summary"]["buy"] + j["summary"]["sell"] < api.volume == j["trades"]["loaded_volume"]
    assert {"spread", "price"} <= set(next(b for b in j["bars"] if b["spread"] == 14)["flags"])
    assert client.get("/api/analysis/41I1H1000?days=30", headers=h).status_code == 402
    assert client.get("/api/analysis/VN30", headers=h).status_code == 404
