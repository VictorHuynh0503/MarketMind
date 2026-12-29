"""Single source of truth for tiers. The frontend renders from GET /api/tiers, so UI and
enforcement cannot drift."""
from __future__ import annotations

from dataclasses import dataclass, asdict

BASIC_KINDS = ("stock", "index", "future")      # tick kinds available without multi_source
ORDER = ["free", "pro", "enterprise"]


@dataclass(frozen=True)
class Tier:
    id: str
    label: str
    tagline: str
    price_monthly_usd: float | None      # indicative only; real price comes from the store
    price_yearly_usd: float | None
    trial_days: int
    messages_per_day: int                # -1 = unlimited
    max_symbols: int                     # -1 = unlimited
    sources: tuple[str, ...]             # ("*",) = all
    min_stream_interval_s: float
    history_days: int
    alerts: int                          # -1 = unlimited
    multi_source: bool
    api_access: bool
    support: str
    cta: str
    popular: bool = False

    def to_dict(self) -> dict:
        d = asdict(self)
        d["sources"] = list(self.sources)
        return d


TIERS: dict[str, Tier] = {
    "free": Tier("free", "Free", "Try it with a live demo", 0, 0, 0,
                 messages_per_day=10, max_symbols=10, sources=("simulated", "iboard"), min_stream_interval_s=5.0,
                 history_days=1, alerts=0, multi_source=False, api_access=False, support="Community",
                 cta="Try the demo"),
    "pro": Tier("pro", "Pro", "For active investors", 9.99, 79.99, 7,
                messages_per_day=300, max_symbols=100, sources=("*",), min_stream_interval_s=1.0,
                history_days=30, alerts=20, multi_source=True, api_access=False, support="Email",
                cta="Start 7-day free trial", popular=True),
    "enterprise": Tier("enterprise", "Enterprise", "For teams and brokerages", None, None, 0,
                       messages_per_day=-1, max_symbols=-1, sources=("*",), min_stream_interval_s=0.0,
                       history_days=365, alerts=-1, multi_source=True, api_access=True, support="Dedicated",
                       cta="Contact sales"),
}


def get_tier(tier_id: str) -> Tier:
    return TIERS.get(tier_id, TIERS["free"])


def allows_source(tier: Tier, source: str) -> bool:
    return "*" in tier.sources or source in tier.sources


def rank(tier_id: str) -> int:
    return ORDER.index(tier_id) if tier_id in ORDER else 0


def comparison_matrix() -> list[dict]:
    """Rows for the comparison table: label + value per tier, computed from the Tier objects."""
    def fmt(v):
        if v is True:
            return "✔"
        if v is False:
            return "—"
        if v == -1:
            return "Unlimited"
        return str(v)

    def src(t: Tier):
        return "All public sources" if t.id == "pro" else ("All + private connectors" if t.id == "enterprise" else "SSI stocks, indices, futures")

    def refresh(t: Tier):
        return {"free": "5 s batches", "pro": "1–5 s", "enterprise": "Real-time stream"}[t.id]

    rows = [
        ("Agent messages / day", lambda t: fmt(t.messages_per_day)),
        ("Data sources", src),
        ("Data refresh", refresh),
        ("Symbols on board", lambda t: fmt(t.max_symbols)),
        ("History window", lambda t: f"{t.history_days} day{'s' if t.history_days != 1 else ''}"),
        ("Alert rules", lambda t: fmt(t.alerts)),
        ("Multi-source questions", lambda t: fmt(t.multi_source)),
        ("API key access", lambda t: fmt(t.api_access)),
        ("Support", lambda t: t.support),
    ]
    return [{"label": label, "values": {tid: fn(t) for tid, t in TIERS.items()}} for label, fn in rows]
