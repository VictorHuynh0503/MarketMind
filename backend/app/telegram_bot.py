"""Telegram bot integration (long polling over Bot API via httpx, no extra SDK)."""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Awaitable, Callable

import httpx

from . import llm
from .config import settings
from .providers.ssi import IBoardProvider, analysis as ssi_analysis, history as ssi_history
from .tiers import BASIC_KINDS, allows_source, get_tier

log = logging.getLogger("telegram")

API_BASE = "https://api.telegram.org/bot{token}/{method}"
MAX_MSG_LEN = 4000

HELP_TEXT = (
    "MarketMind Bot\n\n"
    "Send any question about VN30, stocks, or futures (English or Vietnamese), or use:\n"
    "/analysis <SYMBOL> [days] — spread vs VN30, volume, buy/sell flow & anomalies\n"
    "/a <SYMBOL> [days] — shortcut for /analysis\n"
    "/clear — clear conversation history\n"
    "/help — show this message"
)


def _split_chunks(text: str, limit: int = MAX_MSG_LEN) -> list[str]:
    text = text.strip()
    if len(text) <= limit:
        return [text] if text else []
    out, cur = [], ""
    for line in text.splitlines(keepends=True):
        if len(cur) + len(line) > limit and cur:
            out.append(cur.rstrip())
            cur = ""
        if len(line) > limit:
            for i in range(0, len(line), limit):
                out.append(line[i:i + limit].rstrip())
        else:
            cur += line
    if cur.strip():
        out.append(cur.rstrip())
    return out


class TelegramBot:
    def __init__(
        self,
        token: str,
        get_ticks: Callable[[], Awaitable[list[dict]]],
        get_iboard: Callable[[], IBoardProvider | None],
        allowed_chat_ids: set[int] | None = None,
        channel: str = "",
        tier_name: str = "pro",
    ) -> None:
        self.token = token
        self.get_ticks = get_ticks
        self.get_iboard = get_iboard
        self.allowed_chat_ids = allowed_chat_ids or set()
        self.channel = channel.lstrip("@").strip().lower()
        self.tier = get_tier(tier_name)
        self.histories: dict[int, list[dict]] = {}
        self._offset = 0

    def _is_allowed(self, chat: dict) -> bool:
        if not self.allowed_chat_ids and not self.channel:
            return True
        chat_id = chat.get("id")
        username = (chat.get("username") or "").lstrip("@").strip().lower()
        if chat_id in self.allowed_chat_ids:
            return True
        if self.channel and username == self.channel:
            return True
        return False

    def _url(self, method: str) -> str:
        return API_BASE.format(token=self.token, method=method)

    async def _send(self, client: httpx.AsyncClient, chat_id: int, text: str) -> None:
        for chunk in _split_chunks(text):
            r = await client.post(self._url("sendMessage"), json={"chat_id": chat_id, "text": chunk})
            if r.status_code >= 400:
                log.warning("telegram sendMessage %s: %s", r.status_code, r.text[:200])

    async def _typing(self, client: httpx.AsyncClient, chat_id: int) -> None:
        try:
            await client.post(self._url("sendChatAction"), json={"chat_id": chat_id, "action": "typing"})
        except Exception:  # noqa: BLE001
            pass

    async def _visible_ticks(self) -> list[dict]:
        ticks = [x for x in await self.get_ticks() if allows_source(self.tier, x["source"])]
        if not self.tier.multi_source:
            ticks = [x for x in ticks if x["kind"] in BASIC_KINDS]
        return ticks

    async def _handle_analysis_cmd(self, arg: str) -> str:
        parts = arg.split()
        if not parts:
            return "Usage: /analysis <SYMBOL> [days]\nExample: /analysis 41I1H1000 or /analysis FPT 7"
        symbol = parts[0].upper()
        days = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 1
        days = max(1, min(days, self.tier.history_days))
        ib = self.get_iboard()
        ins = ib.catalog.get(symbol) if ib else None
        if not ins or ins.kind not in ("stock", "future"):
            return f"No analysis available for {symbol}. Try a VN30 stock (e.g. FPT) or future (e.g. 41I1H1000)."
        result = await ssi_analysis.analyse(ib, ins, days, 5)
        if not result:
            return f"{symbol} has no trading history yet."
        return llm.analysis_to_snapshot(result) + llm.DISCLAIMER

    async def handle_text(self, chat_id: int, text: str) -> str:
        msg = text.strip()
        if not msg:
            return ""
        low = msg.lower()
        if low.startswith("/start") or low.startswith("/help"):
            return HELP_TEXT
        if low.startswith("/clear"):
            self.histories.pop(chat_id, None)
            return "Conversation history cleared."
        if low.startswith("/analysis") or low.startswith("/a "):
            arg = re.sub(r"^/(analysis|a)\b", "", msg, count=1, flags=re.I).strip()
            return await self._handle_analysis_cmd(arg)

        history = self.histories.setdefault(chat_id, [])
        ticks = await self._visible_ticks()
        lang = llm.detect_language(msg)
        ib = self.get_iboard() if allows_source(self.tier, "iboard") else None

        hist_data, analysis_data = None, None
        asked = ssi_history.detect(
            msg,
            [str(m.get("content", "")) for m in history if m.get("role") == "user"],
            ib.catalog,
        ) if ib else None
        if asked and ib:
            symbol, days = asked
            ins = ib.catalog[symbol]
            hist_data = await ib.history.get(ins, days, self.tier.history_days, lang)
            if ins.kind in ("stock", "future"):
                analysis_data = await ssi_analysis.analyse(ib, ins, min(days, self.tier.history_days), 5)

        messages, snap, _, lang = llm.build_messages(
            msg,
            history,
            self.tier,
            ticks,
            history_text=ssi_history.to_snapshot(hist_data) if hist_data else "",
            analysis_text=llm.analysis_to_snapshot(analysis_data) if analysis_data else "",
        )

        try:
            reply = await llm.complete_chat(messages)
        except Exception as e:  # noqa: BLE001
            log.warning("telegram LLM unavailable: %s", e)
            reply = (
                llm.analysis_to_snapshot(analysis_data)
                if analysis_data
                else (hist_data["content"] if hist_data else llm.rule_based_answer(snap, lang))
            )

        if not reply:
            reply = llm.rule_based_answer(snap, lang)

        history.append({"role": "user", "content": msg})
        history.append({"role": "assistant", "content": reply})
        if len(history) > 12:
            del history[:-12]

        return reply + llm.DISCLAIMER

    async def poll_once(self, client: httpx.AsyncClient, timeout: int = 25) -> int:
        r = await client.get(
            self._url("getUpdates"),
            params={"offset": self._offset, "timeout": timeout, "allowed_updates": '["message","channel_post"]'},
            timeout=timeout + 10,
        )
        r.raise_for_status()
        updates = r.json().get("result") or []
        handled = 0
        for upd in updates:
            self._offset = max(self._offset, int(upd["update_id"]) + 1)
            msg = upd.get("message") or upd.get("channel_post") or {}
            if (msg.get("from") or {}).get("is_bot"):
                continue
            text = msg.get("text")
            chat = msg.get("chat") or {}
            chat_id = chat.get("id")
            if not text or chat_id is None:
                continue
            if not self._is_allowed(chat):
                log.info("telegram: ignoring unauthorized chat_id=%s username=%s", chat_id, chat.get("username"))
                continue
            handled += 1
            if chat.get("type") != "channel":
                await self._typing(client, chat_id)
            reply = await self.handle_text(chat_id, text)
            if reply:
                await self._send(client, chat_id, reply)
        return handled

    async def run(self) -> None:
        log.info("telegram bot polling started")
        async with httpx.AsyncClient(timeout=httpx.Timeout(40, connect=10)) as client:
            while True:
                try:
                    await self.poll_once(client)
                except asyncio.CancelledError:
                    log.info("telegram bot polling stopped")
                    raise
                except Exception as e:  # noqa: BLE001
                    log.warning("telegram poll error: %s", e)
                    await asyncio.sleep(5)


def make_bot(
    get_ticks: Callable[[], Awaitable[list[dict]]],
    get_iboard: Callable[[], IBoardProvider | None],
) -> TelegramBot | None:
    if not settings.telegram_bot_token:
        return None
    return TelegramBot(
        token=settings.telegram_bot_token,
        get_ticks=get_ticks,
        get_iboard=get_iboard,
        allowed_chat_ids=settings.telegram_allowed_chat_ids,
        channel=settings.telegram_channel,
        tier_name=settings.telegram_tier,
    )
