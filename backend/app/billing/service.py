"""Subscription state machine + entitlement logic + store notification translation.

States:
    none ─purchase(trial)─► trial ─renewed─► active ─renewed─► active
                              │                │  ▲
                              │                │  └─ recovered / renewed
                              │                ├─ payment_failed ─► grace ─ grace_expired ─► expired
                              │                ├─ auto_renew_off ─► cancelled ─ expiry ─► expired
                              └─ expired ◄─────┘
Entitled (Pro) while status ∈ {trial, active, grace, cancelled} AND now < access_until.
The *store* is the source of truth: every transition is applied from verified store events.
"""
from __future__ import annotations

import base64
import json
import time

from .. import db
from ..config import settings
from . import notifications as notif

DAY = 86400.0

PRODUCTS = {
    "marketmind.pro.monthly": {"tier": "pro", "period_days": 30, "price": "$9.99/mo", "group_rank": 1},
    "marketmind.pro.yearly": {"tier": "pro", "period_days": 365, "price": "$79.99/yr", "group_rank": 2},
}
ENTITLED = ("trial", "active", "grace", "cancelled")


class BillingError(Exception):
    def __init__(self, msg: str, status: int = 400):
        super().__init__(msg)
        self.status = status


# --------------------------------------------------------------------------- reads
def get_sub(user_id: str):
    return db.one("SELECT * FROM subscriptions WHERE user_id=?", (user_id,))


def access_until(sub) -> float:
    if not sub:
        return 0.0
    until = sub["expires_at"] or 0.0
    if sub["status"] == "grace" and sub["grace_until"]:
        until = max(until, sub["grace_until"])
    return until


def effective_tier(user_id: str, now: float | None = None) -> str:
    sub = get_sub(user_id)
    now = now or time.time()
    if sub and sub["status"] in ENTITLED and now < access_until(sub):
        return sub["tier"]
    return "free"


def describe(user_id: str, now: float | None = None) -> dict:
    """What Settings → Subscription renders."""
    now = now or time.time()
    sub = get_sub(user_id)
    tier = effective_tier(user_id, now)
    if not sub:
        return {"tier": "free", "status": "none", "can_start_trial": True, "actions": ["subscribe"]}
    status = sub["status"]
    if status in ENTITLED and now >= access_until(sub):
        status = "expired"
    actions: list[str] = []
    if tier == "pro":
        if sub["product_id"].endswith("monthly"):
            actions.append("upgrade_yearly")
        if sub["product_id"].endswith("yearly"):
            actions.append("downgrade_monthly")
        actions += ["cancel", "contact_enterprise"] if sub["auto_renew"] else ["resubscribe_auto_renew", "contact_enterprise"]
        if status == "grace":
            actions.insert(0, "fix_payment")
    else:
        actions = ["resubscribe"]
    return {
        "tier": tier, "status": status, "product_id": sub["product_id"], "store": sub["store"],
        "price_label": sub["price_label"], "auto_renew": bool(sub["auto_renew"]),
        "expires_at": sub["expires_at"], "trial_end": sub["trial_end"] if status == "trial" else None,
        "grace_until": sub["grace_until"] if status == "grace" else None,
        "pending_product": sub["pending_product"],
        "can_start_trial": not sub["trial_used"], "actions": actions,
        "manage_url": {"apple": "https://apps.apple.com/account/subscriptions",
                       "google": "https://play.google.com/store/account/subscriptions"}.get(sub["store"], ""),
    }


# --------------------------------------------------------------------------- verification
def verify_receipt(store: str, receipt: str, product_id: str) -> dict:
    """Return {'original_tx','product_id','expires_at','is_trial'}.

    mock mode : receipt = "mock:<product_id>:<tx>[:notrial]"  (dev/test only)
    real mode : MUST call Apple App Store Server API (GET /inApps/v1/transactions/{id}) or
                Google Play Developer API (purchases.subscriptionsv2.get) with server credentials.
                Intentionally not implemented here: it needs your store credentials.
    """
    if settings.billing_mode != "mock":
        raise BillingError("store verification not configured (set up App Store Server API / Play Developer API)", 501)
    parts = receipt.split(":")
    if len(parts) < 3 or parts[0] != "mock":
        raise BillingError("invalid mock receipt; expected mock:<product_id>:<tx>", 400)
    pid, tx = parts[1], parts[2]
    if pid not in PRODUCTS:
        raise BillingError(f"unknown product {pid}", 400)
    now = time.time()
    is_trial = len(parts) < 4 or parts[3] != "notrial"
    period = settings.trial_days * DAY if is_trial else PRODUCTS[pid]["period_days"] * DAY
    return {"original_tx": tx, "product_id": pid, "expires_at": now + period, "is_trial": is_trial}


# --------------------------------------------------------------------------- transitions
def _ensure_user(user_id: str):
    if not db.one("SELECT 1 FROM users WHERE id=?", (user_id,)):
        raise BillingError("unknown user", 404)


def purchase(user_id: str, store: str, receipt: str, product_id: str, now: float | None = None) -> dict:
    """Idempotent: same original transaction => same result."""
    _ensure_user(user_id)
    now = now or time.time()
    v = verify_receipt(store, receipt, product_id)
    prod = PRODUCTS[v["product_id"]]
    existing = db.one("SELECT * FROM subscriptions WHERE original_tx=?", (v["original_tx"],))
    if existing:
        if existing["user_id"] != user_id:
            raise BillingError("transaction belongs to another account", 409)
        return describe(user_id, now)

    cur = get_sub(user_id)
    trial_used = bool(cur["trial_used"]) if cur else False
    is_trial = v["is_trial"] and not trial_used       # one free trial per account
    expires = v["expires_at"] if is_trial or not v["is_trial"] else now + prod["period_days"] * DAY
    status = "trial" if is_trial else "active"
    trial_end = expires if is_trial else None

    db.q("""INSERT INTO subscriptions(user_id,store,product_id,tier,status,original_tx,started_at,expires_at,trial_end,
            auto_renew,grace_until,pending_product,trial_used,price_label,updated_at)
            VALUES(?,?,?,?,?,?,?,?,?,1,NULL,NULL,?,?,?)
            ON CONFLICT(user_id) DO UPDATE SET store=excluded.store, product_id=excluded.product_id, tier=excluded.tier,
              status=excluded.status, original_tx=excluded.original_tx, started_at=excluded.started_at,
              expires_at=excluded.expires_at, trial_end=excluded.trial_end, auto_renew=1, grace_until=NULL,
              pending_product=NULL, trial_used=excluded.trial_used, price_label=excluded.price_label,
              updated_at=excluded.updated_at""",
         (user_id, store, v["product_id"], prod["tier"], status, v["original_tx"], now, expires, trial_end,
          int(trial_used or is_trial), prod["price"], now))
    db.log_event(user_id, "purchase", f"{v['product_id']} status={status}")
    if is_trial:
        notif.enqueue(user_id, "trial_started", dedupe=f"{user_id}:trial_started:{v['original_tx']}")
    return describe(user_id, now)


def apply_event(user_id: str, event: str, now: float | None = None, **kw) -> dict:
    """Normalised store events (what Apple ASSN v2 / Google RTDN get translated into)."""
    now = now or time.time()
    sub = get_sub(user_id)
    if not sub:
        raise BillingError("no subscription", 404)
    prod = PRODUCTS[sub["product_id"]]
    if event == "renewed":                      # DID_RENEW / SUBSCRIPTION_RENEWED / RECOVERED
        new_exp = kw.get("expires_at") or (max(now, sub["expires_at"] or now) + prod["period_days"] * DAY)
        product = sub["pending_product"] or sub["product_id"]       # deferred downgrade lands now
        p2 = PRODUCTS[product]
        db.q("UPDATE subscriptions SET status='active', expires_at=?, grace_until=NULL, trial_end=NULL, product_id=?, "
             "tier=?, price_label=?, pending_product=NULL, updated_at=? WHERE user_id=?",
             (new_exp, product, p2["tier"], p2["price"], now, user_id))
        notif.enqueue(user_id, "renewed", dedupe=f"{user_id}:renewed:{int(new_exp)}", date=notif.fmt_date(new_exp))
    elif event == "payment_failed":             # DID_FAIL_TO_RENEW / IN_GRACE_PERIOD
        grace = now + settings.grace_days * DAY
        db.q("UPDATE subscriptions SET status='grace', grace_until=?, updated_at=? WHERE user_id=?", (grace, now, user_id))
        notif.enqueue(user_id, "payment_failed", dedupe=f"{user_id}:pf:{int(sub['expires_at'] or 0)}",
                      date=notif.fmt_date(grace))
    elif event in ("expired", "grace_expired", "refund", "revoked"):
        db.q("UPDATE subscriptions SET status='expired', grace_until=NULL, expires_at=?, updated_at=? WHERE user_id=?",
             (min(now, sub["expires_at"] or now) if event in ("refund", "revoked") else (sub["expires_at"] or now), now, user_id))
        notif.enqueue(user_id, "access_lost", dedupe=f"{user_id}:lost:{int(sub['expires_at'] or 0)}")
    elif event == "auto_renew_off":             # user cancelled in the store; access continues
        new_status = "cancelled" if sub["status"] in ("active", "trial") else sub["status"]
        db.q("UPDATE subscriptions SET auto_renew=0, status=?, updated_at=? WHERE user_id=?", (new_status, now, user_id))
        notif.enqueue(user_id, "cancel_confirmed", dedupe=f"{user_id}:cancel:{int(sub['expires_at'] or 0)}",
                      date=notif.fmt_date(sub["expires_at"] or now))
    elif event == "auto_renew_on":
        new_status = "active" if sub["status"] == "cancelled" and (sub["trial_end"] is None) else \
            ("trial" if sub["status"] == "cancelled" else sub["status"])
        db.q("UPDATE subscriptions SET auto_renew=1, status=?, updated_at=? WHERE user_id=?", (new_status, now, user_id))
    elif event == "plan_change":
        target = kw["product_id"]
        if target not in PRODUCTS:
            raise BillingError("unknown product", 400)
        if PRODUCTS[target]["group_rank"] > prod["group_rank"]:      # upgrade: immediate (store prorates)
            p2 = PRODUCTS[target]
            db.q("UPDATE subscriptions SET product_id=?, tier=?, price_label=?, status='active', trial_end=NULL, "
                 "expires_at=?, pending_product=NULL, auto_renew=1, updated_at=? WHERE user_id=?",
                 (target, p2["tier"], p2["price"], now + p2["period_days"] * DAY, now, user_id))
        elif target != sub["product_id"]:                              # downgrade: deferred to period end
            db.q("UPDATE subscriptions SET pending_product=?, updated_at=? WHERE user_id=?", (target, now, user_id))
    else:
        raise BillingError(f"unknown event {event}", 400)
    db.log_event(user_id, event, json.dumps({k: v for k, v in kw.items() if k != "raw"}))
    return describe(user_id, now)


def sweep_expirations(now: float | None = None) -> int:
    """Clock-driven transitions for when a store webhook is late/missed (never extends access)."""
    now = now or time.time()
    n = 0
    for s in db.q("SELECT * FROM subscriptions WHERE status IN ('trial','active','cancelled','grace')"):
        if now >= access_until(s):
            apply_event(s["user_id"], "expired", now=now)
            n += 1
    return n


# --------------------------------------------------------------------------- store notification translators
APPLE_MAP = {
    ("DID_RENEW", None): "renewed",
    ("DID_FAIL_TO_RENEW", None): "payment_failed",
    ("DID_FAIL_TO_RENEW", "GRACE_PERIOD"): "payment_failed",
    ("EXPIRED", None): "expired",
    ("GRACE_PERIOD_EXPIRED", None): "expired",
    ("REFUND", None): "refund",
    ("REVOKE", None): "revoked",
    ("DID_CHANGE_RENEWAL_STATUS", "AUTO_RENEW_DISABLED"): "auto_renew_off",
    ("DID_CHANGE_RENEWAL_STATUS", "AUTO_RENEW_ENABLED"): "auto_renew_on",
}
GOOGLE_MAP = {1: "renewed", 2: "renewed", 3: "auto_renew_off", 6: "payment_failed", 7: "auto_renew_on",
              12: "revoked", 13: "expired"}


def user_for_tx(original_tx: str) -> str | None:
    r = db.one("SELECT user_id FROM subscriptions WHERE original_tx=?", (original_tx,))
    return r["user_id"] if r else None


def decode_jws_payload(jws: str) -> dict:
    """Decode (NOT verify) a JWS payload. Production MUST verify the x5c chain to Apple Root CA G3."""
    if settings.billing_mode != "mock":
        raise BillingError("Apple JWS signature verification not configured", 501)
    body = jws.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))


def handle_apple(signed_payload: str) -> dict:
    p = decode_jws_payload(signed_payload)
    typ, sub_t = p.get("notificationType"), p.get("subtype")
    event = APPLE_MAP.get((typ, sub_t)) or APPLE_MAP.get((typ, None))
    data = p.get("data", {})
    tx = data.get("originalTransactionId") or p.get("originalTransactionId", "")
    uid = user_for_tx(tx)
    if not event or not uid:
        return {"handled": False, "type": typ}
    apply_event(uid, event)
    return {"handled": True, "event": event}


def handle_google(message: dict) -> dict:
    """message = decoded RTDN body: {"subscriptionNotification": {"notificationType": 2, "purchaseToken": "..."}}"""
    sn = message.get("subscriptionNotification") or {}
    event = GOOGLE_MAP.get(sn.get("notificationType"))
    uid = user_for_tx(sn.get("purchaseToken", ""))
    if not event or not uid:
        return {"handled": False}
    apply_event(uid, event)
    return {"handled": True, "event": event}
