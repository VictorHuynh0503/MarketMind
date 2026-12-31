"""Grounded chat over Cursor SDK (when CURSOR_KEY is set) or a vLLM OpenAI-compatible endpoint."""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncIterator

import httpx

from .config import settings
from .search import fold
from .tiers import BASIC_KINDS, Tier, allows_source

PROMPT_DIR = Path(__file__).resolve().parent.parent / "prompts"
WORKSPACE_DIR = Path(__file__).resolve().parents[2]
DISCLAIMER = "\n\n_Market information only — not investment advice. Data may be simulated or delayed._"


def render_template(name: str, **vars: str) -> str:
    text = (PROMPT_DIR / name).read_text(encoding="utf-8")
    for k, v in vars.items():
        text = text.replace("{{" + k + "}}", str(v))
    return text


def detect_language(text: str) -> str:
    vi = re.search(r"[ăâđêôơưáàảãạéèẻẽẹíìỉĩịóòỏõọúùủũụýỳỷỹỵ]", text.lower())
    return "vi" if vi else "en"


def language_hint(lang: str) -> str:
    return ("Reply in Vietnamese (tiếng Việt)." if lang == "vi" else "Reply in the same language as the user's question.")


# ----------------------------------------------------------------------------- snapshot & payload grouping
def build_snapshot(question: str, ticks: list[dict], tier: Tier, max_lines: int = 40) -> tuple[str, list[str], float]:
    """Select what to show the model: mentioned symbols + top movers (+ weather if multi-source)."""
    allowed = [t for t in ticks if allows_source(tier, t["source"])]
    if not tier.multi_source:
        allowed = [t for t in allowed if t["kind"] in BASIC_KINDS]
    qf = fold(question)
    tokens = set(re.findall(r"[a-z0-9\.]{2,}", qf))
    stocks = [t for t in allowed if t["kind"] == "stock"]
    others = [t for t in allowed if t["kind"] != "stock"]

    mentioned = [t for t in allowed if fold(t["symbol"]) in tokens or fold(t["symbol"]).split(".")[0] in tokens]
    sector_hits = [t for t in stocks if fold(t["extra"].get("sector", "")) and fold(t["extra"]["sector"]) in qf]
    movers = sorted(stocks, key=lambda t: abs(t["change_pct"]), reverse=True)[:8]
    breadth_up = sum(1 for t in stocks if t["change_pct"] > 0)
    breadth_dn = sum(1 for t in stocks if t["change_pct"] < 0)

    picked: dict[str, dict] = {}
    for t in mentioned + sector_hits + movers + others:
        picked.setdefault(f"{t['source']}:{t['symbol']}", t)
    lines = []
    for t in list(picked.values())[:max_lines]:
        if t["kind"] == "stock":
            lines.append(f"{t['symbol']} [{t['extra'].get('sector', '')}] price={t['price']} chg={t['change']:+} "
                         f"({t['change_pct']:+}%) vol={int(t['volume'])} src={t['source']}")
        else:
            ex = ", ".join(f"{k}={v}" for k, v in t["extra"].items())
            lines.append(f"{t['symbol']} value={t['price']} {ex} src={t['source']}")
    if stocks:
        lines.append(f"BREADTH: advancers={breadth_up} decliners={breadth_dn} total={len(stocks)}")
    as_of = max((t["ts"] for t in allowed), default=time.time())
    return "\n".join(lines) or "(no data yet)", sorted({t["source"] for t in allowed}), as_of


def analysis_to_snapshot(analysis: dict) -> str:
    """Summarize a ticker's VN30 comparison, buy/sell flow, and anomalies for the LLM payload."""
    s = analysis.get("summary") or {}
    sym = analysis.get("symbol", "")
    bench = analysis.get("benchmark", "VN30")
    unit = analysis.get("spread_unit", "points")
    lines = [f"ANALYSIS {sym} vs {bench} (days={analysis.get('days', 1)}, session={analysis.get('session', '')}):"]
    if s.get("spread_last") is not None:
        lines.append(
            f"  spread_to_{bench}: last={s['spread_last']:+} {unit}, median={s.get('spread_median')}, "
            f"range=[{s.get('spread_min')}, {s.get('spread_max')}]"
        )
    if s.get("volume") is not None:
        v_norm = f" ({s['volume_vs_normal']}x normal)" if s.get("volume_vs_normal") is not None else ""
        lines.append(f"  volume: {int(s['volume']):,}{v_norm}")
    if s.get("buy_share") is not None:
        buy_pct = round(s["buy_share"] * 100, 1)
        sell_pct = round((1 - s["buy_share"]) * 100, 1)
        top_p = f", most_traded_price={s['top_price']}" if s.get("top_price") is not None else ""
        lines.append(f"  flow: buy={int(s.get('buy', 0)):,} ({buy_pct}%), sell={int(s.get('sell', 0)):,} ({sell_pct}%){top_p}")
    trades = analysis.get("trades") or {}
    if trades.get("progress") is not None and trades["progress"] < 0.999:
        lines.append(f"  trade_tape_loaded: {round(trades['progress'] * 100, 1)}% (partial)")
    anoms = analysis.get("anomalies") or []
    if anoms:
        lines.append(f"  anomalies ({len(anoms)}):")
        for a in anoms[:8]:
            lines.append(f"    - [{a.get('type')}] {a.get('label', '')}: {a.get('detail', '')}")
    else:
        lines.append("  anomalies: none")
    return "\n".join(lines)


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


# ----------------------------------------------------------------------------- fallback
def rule_based_answer(snapshot: str, lang: str) -> str:
    """Deterministic summary used when the LLM is unreachable (FR-13)."""
    lines = [l for l in snapshot.splitlines() if not l.startswith("BREADTH")]
    breadth = next((l for l in snapshot.splitlines() if l.startswith("BREADTH")), "")
    head = "⚠️ Mô hình ngôn ngữ đang tạm thời không khả dụng — đây là tóm tắt tự động:" if lang == "vi" else \
        "⚠️ The language model is temporarily unavailable — here is an automatic summary:"
    return head + "\n\n" + "\n".join(f"- {l}" for l in lines[:12]) + (f"\n\n{breadth}" if breadth else "")


# ----------------------------------------------------------------------------- Cursor SDK & vLLM streaming
def _messages_to_prompt(messages: list[dict]) -> str:
    """Group OpenAI-style chat messages into a single structured prompt for Cursor SDK."""
    parts = []
    for m in messages:
        role = m.get("role", "user").upper()
        content = str(m.get("content", "")).strip()
        if content:
            parts.append(f"[{role}]\n{content}")
    return "\n\n".join(parts)


async def stream_cursor(messages: list[dict]) -> AsyncIterator[str]:
    """Stream a reply from Cursor via cursor-sdk in a worker thread with ProactorEventLoop on Windows."""
    import asyncio
    from cursor_sdk import AsyncClient, LocalAgentOptions

    prompt = _messages_to_prompt(messages)
    caller_loop = asyncio.get_running_loop()
    queue: asyncio.Queue[tuple[str, object]] = asyncio.Queue()

    async def _run_cursor() -> None:
        async with await AsyncClient.launch_bridge(workspace=str(WORKSPACE_DIR)) as client:
            async with await client.agents.create(
                model=settings.cursor_model,
                api_key=settings.cursor_api_key,
                local=LocalAgentOptions(cwd=str(WORKSPACE_DIR)),
            ) as agent:
                run = await agent.send(prompt)
                async for chunk in run.iter_text():
                    if chunk:
                        caller_loop.call_soon_threadsafe(queue.put_nowait, ("chunk", chunk))
                result = await run.wait()
                if result.status == "error":
                    raise RuntimeError(f"Cursor agent run failed: {result.id}")

    def _worker() -> None:
        loop_cls = getattr(asyncio, "ProactorEventLoop", asyncio.new_event_loop)
        worker_loop = loop_cls()
        asyncio.set_event_loop(worker_loop)
        try:
            worker_loop.run_until_complete(_run_cursor())
        except Exception as exc:  # noqa: BLE001
            caller_loop.call_soon_threadsafe(queue.put_nowait, ("error", exc))
        finally:
            worker_loop.close()
            caller_loop.call_soon_threadsafe(queue.put_nowait, ("done", None))

    task = asyncio.create_task(asyncio.to_thread(_worker))
    try:
        while True:
            kind, payload = await queue.get()
            if kind == "chunk":
                yield str(payload)
            elif kind == "error":
                raise payload  # type: ignore[misc]
            else:
                break
    finally:
        await task


async def stream_vllm(messages: list[dict]) -> AsyncIterator[str]:
    """Yield text deltas from vLLM. Raises httpx errors if unreachable."""
    body = {"model": settings.vllm_model, "messages": messages, "stream": True,
            "temperature": 0.3, "max_tokens": 700}
    headers = {"Authorization": f"Bearer {settings.vllm_api_key}"}
    async with httpx.AsyncClient(timeout=httpx.Timeout(settings.llm_timeout_s, connect=5)) as c:
        async with c.stream("POST", f"{settings.vllm_base_url}/chat/completions", json=body, headers=headers) as r:
            r.raise_for_status()
            async for line in r.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    return
                try:
                    delta = json.loads(data)["choices"][0]["delta"].get("content")
                except (KeyError, IndexError, json.JSONDecodeError):
                    continue
                if delta:
                    yield delta


async def stream_chat(messages: list[dict]) -> AsyncIterator[str]:
    """Route to Cursor SDK when CURSOR_KEY is configured, otherwise vLLM."""
    if settings.cursor_api_key:
        async for chunk in stream_cursor(messages):
            yield chunk
    else:
        async for chunk in stream_vllm(messages):
            yield chunk


async def complete_chat(messages: list[dict]) -> str:
    """Collect a full reply from the active LLM backend."""
    chunks = [c async for c in stream_chat(messages)]
    return "".join(chunks).strip()


def build_messages(question: str, history: list[dict], tier: Tier, ticks: list[dict],
                   history_text: str = "", analysis_text: str = ""):
    snapshot, sources, as_of = build_snapshot(question, ticks, tier)
    sections = [s for s in (analysis_text, history_text, snapshot) if s]
    grouped_snapshot = "\n\n".join(sections)
    lang = detect_language(question)
    system = render_template("system.md", tier=tier.label, as_of=iso(as_of), sources=", ".join(sources) or "none",
                             snapshot=grouped_snapshot, language_hint=language_hint(lang))
    hist = [m for m in history if m.get("role") in ("user", "assistant")][-6:]
    return ([{"role": "system", "content": system}] + hist + [{"role": "user", "content": question}],
            grouped_snapshot, as_of, lang)
