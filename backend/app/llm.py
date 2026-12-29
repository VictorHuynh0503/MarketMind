"""Grounded chat over a vLLM OpenAI-compatible endpoint (raw REST + SSE, no SDK)."""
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


# ----------------------------------------------------------------------------- snapshot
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


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


# ----------------------------------------------------------------------------- fallback
def rule_based_answer(snapshot: str, lang: str) -> str:
    """Deterministic summary used when vLLM is unreachable (FR-13)."""
    lines = [l for l in snapshot.splitlines() if not l.startswith("BREADTH")]
    breadth = next((l for l in snapshot.splitlines() if l.startswith("BREADTH")), "")
    head = "⚠️ Mô hình ngôn ngữ đang tạm thời không khả dụng — đây là tóm tắt tự động:" if lang == "vi" else \
        "⚠️ The language model is temporarily unavailable — here is an automatic summary:"
    return head + "\n\n" + "\n".join(f"- {l}" for l in lines[:10]) + (f"\n\n{breadth}" if breadth else "")


# ----------------------------------------------------------------------------- streaming
async def stream_chat(messages: list[dict]) -> AsyncIterator[str]:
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


def build_messages(question: str, history: list[dict], tier: Tier, ticks: list[dict],
                   history_text: str = ""):
    snapshot, sources, as_of = build_snapshot(question, ticks, tier)
    if history_text:
        snapshot = f"{history_text}\n\n{snapshot}"
    lang = detect_language(question)
    system = render_template("system.md", tier=tier.label, as_of=iso(as_of), sources=", ".join(sources) or "none",
                             snapshot=snapshot, language_hint=language_hint(lang))
    hist = [m for m in history if m.get("role") in ("user", "assistant")][-6:]
    return ([{"role": "system", "content": system}] + hist + [{"role": "user", "content": question}],
            snapshot, as_of, lang)
