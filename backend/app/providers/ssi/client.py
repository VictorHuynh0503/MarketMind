from __future__ import annotations

import httpx

HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "vi",
    "origin": "https://iboard.ssi.com.vn",
    "referer": "https://iboard.ssi.com.vn/",
    "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/159.0.0.0 Safari/537.36 Edg/159.0.0.0",
}


class IBoardClient:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._http = httpx.AsyncClient(headers=HEADERS, timeout=15, transport=transport)
        self._cache: dict[str, tuple[str, dict | list]] = {}     # url -> (etag, data)

    async def get(self, url: str, cache: bool = True):
        """Return the `data` part of a response. With cache=True an unchanged response costs only a 304."""
        cached = self._cache.get(url)
        r = await self._http.get(url, headers={"if-none-match": cached[0]} if cached else {})
        if r.status_code == 304 and cached:
            return cached[1]
        r.raise_for_status()
        body = r.json()
        if body.get("code") != "SUCCESS" or not body.get("data"):
            raise ValueError(f"unexpected iBoard response for {url}: {body.get('message')}")
        if cache and r.headers.get("etag"):
            self._cache[url] = (r.headers["etag"], body["data"])
        return body["data"]
