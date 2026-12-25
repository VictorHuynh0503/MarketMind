"""Instrument search. Meilisearch over raw REST (no SDK); in-memory fallback with the same behaviour
(diacritic-insensitive substring/prefix scoring)."""
from __future__ import annotations

import unicodedata

import httpx

from .config import settings
from .models import Instrument

INDEX = "instruments"


def fold(s: str) -> str:
    """Lowercase + strip Vietnamese diacritics (đ -> d)."""
    s = s.replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn").lower()


class MemorySearch:
    mode = "memory"

    def __init__(self) -> None:
        self.docs: dict[str, dict] = {}

    async def setup(self) -> None: ...

    async def index(self, items: list[Instrument]) -> None:
        for i in items:
            self.docs[i.id] = i.to_dict()

    async def search(self, q: str, limit: int = 10, source: str | None = None) -> list[dict]:
        qf = fold(q.strip())
        scored = []
        for d in self.docs.values():
            if source and d["source"] != source:
                continue
            sym, name, sec = fold(d["symbol"]), fold(d["name"]), fold(d["sector"])
            if not qf:
                score = 1
            elif sym == qf:
                score = 100
            elif sym.startswith(qf):
                score = 80
            elif qf in sym:
                score = 60
            elif name.startswith(qf):
                score = 50
            elif qf in name or qf in sec:
                score = 30
            else:
                continue
            scored.append((score, d))
        scored.sort(key=lambda x: (-x[0], x[1]["symbol"]))
        return [d for _, d in scored[:limit]]


class MeiliSearch:
    mode = "meilisearch"

    def __init__(self, url: str, key: str) -> None:
        self.url = url.rstrip("/")
        self.h = {"Authorization": f"Bearer {key}"} if key else {}
        self.http = httpx.AsyncClient(timeout=10, headers=self.h)

    async def setup(self) -> None:
        await self.http.post(f"{self.url}/indexes", json={"uid": INDEX, "primaryKey": "id"})
        await self.http.patch(f"{self.url}/indexes/{INDEX}/settings", json={
            "searchableAttributes": ["symbol", "name", "sector"],
            "filterableAttributes": ["source", "exchange", "kind"],
            "sortableAttributes": ["symbol"],
            "rankingRules": ["words", "typo", "proximity", "attribute", "exactness"],
        })

    async def index(self, items: list[Instrument]) -> None:
        # Meilisearch normalises diacritics by default, so "ngan hang" matches "Ngân hàng".
        docs = [i.to_dict() for i in items]
        if docs:
            r = await self.http.post(f"{self.url}/indexes/{INDEX}/documents", json=docs)
            r.raise_for_status()

    async def search(self, q: str, limit: int = 10, source: str | None = None) -> list[dict]:
        body: dict = {"q": q, "limit": limit}
        if source:
            body["filter"] = f'source = "{source}"'
        r = await self.http.post(f"{self.url}/indexes/{INDEX}/search", json=body)
        r.raise_for_status()
        return r.json()["hits"]


def make_search():
    if settings.meili_url:
        return MeiliSearch(settings.meili_url, settings.meili_key)
    return MemorySearch()
