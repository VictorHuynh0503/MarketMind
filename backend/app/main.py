"""MarketMind API (FastAPI). Run:  uvicorn app.main:app --reload"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from contextlib import asynccontextmanager
from datetime import date

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from . import auth, db, llm
from .billing import notifications as notif
from .billing import service as billing
from .bus import make_bus
from .config import settings
from .ingest import Ingestor
from .providers import build_providers
from .search import make_search
from .tiers import TIERS, allows_source, comparison_matrix, get_tier, rank

log = logging.getLogger("api")


class State:
    bus = None
    search = None
    ingestor: Ingestor | None = None
    tasks: list[asyncio.Task] = []


S = State()


async def _notify_loop():
    sender = notif.make_sender()
    while True:
        try:
            billing.sweep_expirations()
            notif.schedule_time_based()
            await notif.dispatch_due(sender)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            log.warning("notify loop: %s", e)
        await asyncio.sleep(settings.notify_tick_s)


@asynccontextmanager
async def lifespan(app: FastAPI):
    S.bus, S.search = make_bus(), make_search()
    S.ingestor = Ingestor(build_providers(), S.bus, S.search)
    if settings.run_background:
        await S.ingestor.start()
        S.tasks = [asyncio.create_task(_notify_loop())]
    yield
    for t in S.tasks:
        t.cancel()
    if S.ingestor:
        await S.ingestor.stop()
    await S.bus.close()


app = FastAPI(title="MarketMind API", version="1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(billing.BillingError)
async def _billing_err(_: Request, e: billing.BillingError):
    return JSONResponse({"error": str(e)}, status_code=e.status)


def upgrade_required(feature: str, required: str = "pro", detail: str = ""):
    return HTTPException(402, {"error": "upgrade_required", "feature": feature, "required_tier": required,
                               "detail": detail})


# ----------------------------------------------------------------------------- public
@app.get("/api/health")
async def health():
    return {"ok": True, "bus": S.bus.mode, "search": S.search.mode, "billing_mode": settings.billing_mode,
            "llm": {"base_url": settings.vllm_base_url, "model": settings.vllm_model},
            "providers": list(S.ingestor.status.values()) if S.ingestor else []}


@app.get("/api/tiers")
async def tiers():
    return {"tiers": [t.to_dict() for t in TIERS.values()], "matrix": comparison_matrix(),
            "products": billing.PRODUCTS, "trial_days": settings.trial_days}


@app.post("/api/demo/session")
async def demo_session():
    """'Try the demo' — anonymous Free user, no signup/payment."""
    uid, token = auth.create_demo_user()
    return {"user_id": uid, "token": token, "tier": "free", "expires_in": settings.demo_token_ttl_s}


# ----------------------------------------------------------------------------- user
def _used_today(uid: str) -> int:
    r = db.one("SELECT messages FROM usage WHERE user_id=? AND day=?", (uid, date.today().isoformat()))
    return r["messages"] if r else 0


def _quota(p: auth.Principal) -> dict:
    t = get_tier(p.tier)
    used = _used_today(p.uid)
    limit = t.messages_per_day
    return {"used": used, "limit": limit, "remaining": None if limit < 0 else max(0, limit - used)}


@app.get("/api/me")
async def me(p: auth.Principal = Depends(auth.current_user)):
    return {"user_id": p.uid, "tier": p.tier, "limits": get_tier(p.tier).to_dict(), "quota": _quota(p),
            "subscription": billing.describe(p.uid)}


class DeviceIn(BaseModel):
    push_token: str | None = None
    locale: str = "en"
    push_marketing: bool = False


@app.post("/api/devices")
async def register_device(d: DeviceIn, p: auth.Principal = Depends(auth.current_user)):
    db.q("UPDATE users SET push_token=?, locale=?, push_marketing=? WHERE id=?",
         (d.push_token, d.locale if d.locale in ("en", "vi") else "en", int(d.push_marketing), p.uid))
    return {"ok": True}


@app.get("/api/notifications")
async def my_notifications(p: auth.Principal = Depends(auth.current_user)):
    rows = db.q("SELECT id,kind,title,body,deeplink,send_at,sent_at FROM notifications WHERE user_id=? "
                "ORDER BY id DESC LIMIT 30", (p.uid,))
    return {"items": [dict(r) for r in rows]}


# ----------------------------------------------------------------------------- data
async def _visible_ticks(p: auth.Principal) -> list[dict]:
    t = get_tier(p.tier)
    ticks = [x for x in await S.bus.latest() if allows_source(t, x["source"])]
    if not t.multi_source:
        ticks = [x for x in ticks if x["kind"] == "stock"]
    stocks = sorted((x for x in ticks if x["kind"] == "stock"), key=lambda x: x["symbol"])
    if t.max_symbols >= 0:
        keep = {(x["source"], x["symbol"]) for x in stocks[: t.max_symbols]}
        ticks = [x for x in ticks if x["kind"] != "stock" or (x["source"], x["symbol"]) in keep]
    return ticks


@app.get("/api/sources")
async def sources(p: auth.Principal = Depends(auth.current_user)):
    t = get_tier(p.tier)
    return {"sources": [{**s, "locked": not allows_source(t, s["name"])} for s in S.ingestor.status.values()]}


@app.get("/api/snapshot")
async def snapshot(p: auth.Principal = Depends(auth.current_user)):
    t = get_tier(p.tier)
    ticks = await _visible_ticks(p)
    return {"tier": p.tier, "min_interval_s": t.min_stream_interval_s, "ticks": ticks, "server_ts": time.time(),
            "hidden_symbols": max(0, len(await S.bus.latest()) - len(ticks))}


@app.get("/api/search")
async def search(q: str = "", limit: int = Query(10, le=50), p: auth.Principal = Depends(auth.current_user)):
    t = get_tier(p.tier)
    hits = await S.search.search(q, limit=limit * 3)
    hits = [h for h in hits if allows_source(t, h["source"])][:limit]
    locked = 0
    if not t.multi_source:
        locked = len([h for h in await S.search.search(q, limit=50) if not allows_source(t, h["source"])])
    return {"hits": hits, "locked_hits": locked, "engine": S.search.mode}


@app.get("/api/history")
async def history(source: str, symbol: str, n: int = Query(60, le=300), p: auth.Principal = Depends(auth.current_user)):
    if not allows_source(get_tier(p.tier), source):
        raise upgrade_required("source:" + source)
    pts = await S.bus.history(source, symbol, n)
    return {"source": source, "symbol": symbol, "points": [{"ts": a, "price": b} for a, b in pts]}


@app.get("/api/stream")
async def stream(token: str, request: Request):
    """SSE price stream. EventSource can't send headers, so the demo/session token is a query param."""
    p = auth.Principal(auth.verify(token)["sub"])
    t = get_tier(p.tier)
    interval = max(t.min_stream_interval_s, 0.25)

    async def gen():
        yield f"event: hello\ndata: {json.dumps({'tier': p.tier, 'interval_s': interval})}\n\n"
        yield f"event: ticks\ndata: {json.dumps(await _visible_ticks(p))}\n\n"
        pending: dict[str, dict] = {}
        visible_syms = {(x['source'], x['symbol']) for x in await _visible_ticks(p)}
        sub = S.bus.subscribe(from_now=True).__aiter__()
        nxt = asyncio.ensure_future(sub.__anext__())
        last_flush = time.time()
        try:
            while not await request.is_disconnected():
                done, _ = await asyncio.wait({nxt}, timeout=max(0.1, interval - (time.time() - last_flush)))
                if done:
                    tk = nxt.result()
                    nxt = asyncio.ensure_future(sub.__anext__())
                    if (tk["source"], tk["symbol"]) in visible_syms:
                        pending[f"{tk['source']}:{tk['symbol']}"] = tk
                if time.time() - last_flush >= interval:
                    if pending:
                        yield f"event: ticks\ndata: {json.dumps(list(pending.values()))}\n\n"
                        pending.clear()
                    else:
                        yield ": keepalive\n\n"
                    last_flush = time.time()
        finally:
            nxt.cancel()

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ----------------------------------------------------------------------------- chat
class ChatIn(BaseModel):
    message: str
    history: list[dict] = []


@app.post("/api/chat")
async def chat(body: ChatIn, p: auth.Principal = Depends(auth.current_user)):
    t = get_tier(p.tier)
    msg = body.message.strip()
    if not msg:
        raise HTTPException(400, "empty message")
    if len(msg) > 2000:
        raise HTTPException(400, "message too long")
    used = _used_today(p.uid)
    if t.messages_per_day >= 0 and used >= t.messages_per_day:
        raise upgrade_required("messages", "pro", f"Daily limit of {t.messages_per_day} messages reached")
    db.q("INSERT INTO usage(user_id,day,messages) VALUES(?,?,1) ON CONFLICT(user_id,day) DO UPDATE SET messages=messages+1",
         (p.uid, date.today().isoformat()))
    remaining = None if t.messages_per_day < 0 else max(0, t.messages_per_day - used - 1)
    if remaining == 2 and p.tier == "free":
        notif.enqueue(p.uid, "quota_nudge", dedupe=f"{p.uid}:quota:{date.today()}")

    ticks = await _visible_ticks(p)      # same tier-filtered view as the board: the agent never sees more than the user
    messages, snap, as_of, lang = llm.build_messages(msg, body.history, t, ticks)

    async def gen():
        yield f"event: meta\ndata: {json.dumps({'as_of': as_of, 'remaining': remaining, 'tier': p.tier, 'snapshot': snap})}\n\n"
        degraded = False
        try:
            async for delta in llm.stream_chat(messages):
                yield f"event: token\ndata: {json.dumps(delta)}\n\n"
        except Exception as e:  # noqa: BLE001  — vLLM down/slow: deterministic fallback (FR-13)
            log.warning("vLLM unavailable: %s", e)
            degraded = True
            yield f"event: token\ndata: {json.dumps(llm.rule_based_answer(snap, lang))}\n\n"
        yield f"event: token\ndata: {json.dumps(llm.DISCLAIMER)}\n\n"
        yield f"event: done\ndata: {json.dumps({'degraded_llm': degraded})}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


# ----------------------------------------------------------------------------- billing
class VerifyIn(BaseModel):
    store: str                    # "apple" | "google"
    receipt: str                  # StoreKit2 signed transaction (JWS) | Play purchaseToken
    product_id: str


@app.post("/api/billing/verify")
async def billing_verify(b: VerifyIn, p: auth.Principal = Depends(auth.current_user)):
    if b.store not in ("apple", "google"):
        raise HTTPException(400, "store must be apple|google")
    return billing.purchase(p.uid, b.store, b.receipt, b.product_id)


@app.post("/api/billing/restore")
async def billing_restore(b: VerifyIn, p: auth.Principal = Depends(auth.current_user)):
    """Restore Purchases (App Store guideline 3.1.1): re-verify the receipt the store hands the client."""
    return billing.purchase(p.uid, b.store, b.receipt, b.product_id)


@app.get("/api/billing/subscription")
async def billing_subscription(p: auth.Principal = Depends(auth.current_user)):
    return billing.describe(p.uid)


@app.post("/api/billing/apple/notify")
async def apple_notify(body: dict):
    return billing.handle_apple(body.get("signedPayload", ""))


@app.post("/api/billing/google/notify")
async def google_notify(body: dict):
    data = (body.get("message") or {}).get("data", "")
    msg = json.loads(base64.b64decode(data)) if data else body
    return billing.handle_google(msg)


class DevEventIn(BaseModel):
    event: str | None = None             # renewed|payment_failed|expired|auto_renew_off|auto_renew_on|plan_change|refund
    product_id: str | None = None
    advance_days: float = 0              # simulate time passing (runs sweeps + schedulers + dispatch)


@app.post("/api/billing/dev/event")
async def dev_event(b: DevEventIn, p: auth.Principal = Depends(auth.current_user)):
    """Stands in for Apple/Google server notifications in local dev. Disabled outside mock mode."""
    if settings.billing_mode != "mock":
        raise HTTPException(404)
    now = time.time() + b.advance_days * 86400
    if b.event:
        kw = {"product_id": b.product_id} if b.product_id else {}
        billing.apply_event(p.uid, b.event, now=now, **kw)
    if b.advance_days:
        billing.sweep_expirations(now)
        notif.schedule_time_based(now)
        await notif.dispatch_due(now=now)
    return billing.describe(p.uid, now)
