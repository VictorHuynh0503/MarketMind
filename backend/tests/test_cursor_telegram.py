"""Tests for Cursor SDK routing, grouped chat payload, and Telegram bot."""
import asyncio

from app import llm, telegram_bot
from app.config import settings
from app.tiers import get_tier


def test_analysis_snapshot_and_grouped_payload():
    sample_analysis = {
        "symbol": "41I1H1000",
        "benchmark": "VN30",
        "days": 1,
        "session": "2026-12-30",
        "spread_unit": "points",
        "summary": {
            "spread_last": 7.5,
            "spread_median": 6.8,
            "spread_min": 4.1,
            "spread_max": 10.2,
            "volume": 250000,
            "volume_vs_normal": 1.45,
            "buy": 130000,
            "sell": 120000,
            "buy_share": 0.52,
            "top_price": 1650.0,
        },
        "anomalies": [{"type": "volume", "label": "10:00", "detail": "Volume 15,000 is 7.0x normal"}],
    }
    text = llm.analysis_to_snapshot(sample_analysis)
    assert "ANALYSIS 41I1H1000 vs VN30" in text
    assert "spread_to_VN30: last=+7.5 points" in text
    assert "buy=130,000 (52.0%)" in text
    assert "Volume 15,000 is 7.0x normal" in text

    msgs, snap, _, lang = llm.build_messages(
        "Analyze 41I1H1000",
        [{"role": "user", "content": "hi"}],
        get_tier("pro"),
        [],
        analysis_text=text,
    )
    assert lang == "en"
    assert "ANALYSIS 41I1H1000 vs VN30" in snap
    prompt = llm._messages_to_prompt(msgs)
    assert "[SYSTEM]" in prompt and "[USER]\nAnalyze 41I1H1000" in prompt


def test_stream_chat_routes_to_cursor_when_key_set(monkeypatch):
    called = []

    async def fake_cursor(messages):
        called.append("cursor")
        yield "hello from cursor"

    async def fake_vllm(messages):
        called.append("vllm")
        yield "hello from vllm"

    monkeypatch.setattr(llm, "stream_cursor", fake_cursor)
    monkeypatch.setattr(llm, "stream_vllm", fake_vllm)

    monkeypatch.setattr(settings, "cursor_api_key", "cursor_test_key")
    out = asyncio.run(llm.complete_chat([{"role": "user", "content": "ping"}]))
    assert out == "hello from cursor"
    assert called == ["cursor"]

    monkeypatch.setattr(settings, "cursor_api_key", "")
    out2 = asyncio.run(llm.complete_chat([{"role": "user", "content": "ping"}]))
    assert out2 == "hello from vllm"
    assert called == ["cursor", "vllm"]


def test_telegram_bot_commands_and_chat(monkeypatch):
    async def fake_ticks():
        return [
            {
                "source": "iboard",
                "symbol": "FPT",
                "kind": "stock",
                "price": 120.5,
                "change": 1.5,
                "change_pct": 1.26,
                "volume": 3000000,
                "ts": 1700000000.0,
                "extra": {"sector": "Tech"},
            }
        ]

    async def fake_complete(messages):
        return "FPT is trading at 120.5 (+1.26%)."

    monkeypatch.setattr(llm, "complete_chat", fake_complete)

    bot = telegram_bot.TelegramBot(
        token="test-token",
        get_ticks=fake_ticks,
        get_iboard=lambda: None,
    )

    help_reply = asyncio.run(bot.handle_text(123, "/start"))
    assert "/analysis" in help_reply

    chat_reply = asyncio.run(bot.handle_text(123, "How is FPT doing?"))
    assert "FPT is trading at 120.5" in chat_reply
    assert len(bot.histories[123]) == 2

    clear_reply = asyncio.run(bot.handle_text(123, "/clear"))
    assert "cleared" in clear_reply.lower()
    assert 123 not in bot.histories


def test_telegram_split_chunks():
    long_text = "line\n" * 1000
    chunks = telegram_bot._split_chunks(long_text, limit=100)
    assert len(chunks) > 1
    assert all(len(c) <= 100 for c in chunks)


def test_telegram_channel_matching():
    bot = telegram_bot.TelegramBot(
        token="test-token",
        get_ticks=lambda: asyncio.sleep(0, result=[]),
        get_iboard=lambda: None,
        channel="@vincent_signal",
    )
    assert bot._is_allowed({"id": -100123456, "type": "channel", "username": "vincent_signal"})
    assert bot._is_allowed({"id": -100123456, "type": "channel", "username": "VINCENT_SIGNAL"})
    assert not bot._is_allowed({"id": -100999999, "type": "channel", "username": "other_channel"})
