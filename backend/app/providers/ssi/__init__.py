"""Everything that talks to SSI.

endpoints.py    every iBoard URL in one place: add new ones here
client.py       HTTP access with ETag caching
iboard.py       live quotes: VN30/VN100 stocks, indices, index futures
history.py      daily / intraday candles for one ticker
trades.py       every matched trade of one ticker, with buyer/seller side
analysis.py     ticker vs index: spread, volume, buying/selling per price, anomalies
store.py        SQLite reads and writes
fastconnect.py  official FastConnect API (needs SSI_CONSUMER_ID/SECRET)
"""
from .fastconnect import SSIProvider
from .iboard import IBoardProvider

__all__ = ["IBoardProvider", "SSIProvider"]
