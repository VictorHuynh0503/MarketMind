"""URLs used by the SSI iBoard website. Undocumented: they can change without notice."""
from ...config import settings

QUERY = settings.iboard_base_url
CHART = settings.iboard_chart_url

# stock groups polled for the board; a stock in several groups is shown once
STOCK_GROUPS = {
    "VN30": f"{QUERY}/stock/group/VN30",
    "VN100": f"{QUERY}/stock/group/VN100",
}

# index value + ~1-minute points of the current session
INDICES = {
    "VNINDEX": f"{QUERY}/exchange-index/VNINDEX?hasHistory=true",
    "VN30": f"{QUERY}/exchange-index/VN30?hasHistory=true",
    "VN100": f"{QUERY}/exchange-index/VN100?hasHistory=true",
}

DERIVATIVES = f"{QUERY}/stock/exchange/vnf?hasVN30=true&hasVN100=true"



def trades(symbol: str, last_id: str | None = None) -> str:
    """Matched trades of the current session, newest first; 100 is the largest page SSI accepts."""
    return f"{QUERY}/le-table/stock/{symbol}?pageSize=100" + (f"&lastId={last_id}" if last_id else "")


def chart_history(symbol: str, resolution: str, start: int, end: int) -> str:
    """OHLCV candles. resolution: "1D" (daily) or "1" (one minute)."""
    return f"{CHART}/statistics/charts/history?resolution={resolution}&symbol={symbol}&from={start}&to={end}"
