import asyncio
import os
import tempfile
import time

import pytest
from fastapi.testclient import TestClient

os.environ["RUN_BACKGROUND"] = "false"
os.environ["PROVIDERS"] = "simulated"
os.environ["BILLING_MODE"] = "mock"
os.environ["VLLM_BASE_URL"] = "http://127.0.0.1:9/v1"   # unreachable => exercises fallback
os.environ["CURSOR_KEY"] = ""
os.environ["CURSOR_API_KEY"] = ""
os.environ["TELEGRAM_BOT_TOKEN"] = ""

from app import db, llm  # noqa: E402
from app.billing import service as billing  # noqa: E402
from app.billing import notifications as notif  # noqa: E402
from app.main import S, app  # noqa: E402
from app.providers.simulated import SimulatedProvider  # noqa: E402
from app.search import MemorySearch, fold  # noqa: E402
from app.tiers import TIERS, get_tier  # noqa: E402

DAY = 86400


@pytest.fixture()
def client():
    db.reset(tempfile.mktemp(suffix=".db"))
    with TestClient(app) as c:
        # background is off, so prime data manually
        loop = asyncio.new_event_loop()
        loop.run_until_complete(S.ingestor.index_all())
        for p in S.ingestor.providers:
            loop.run_until_complete(S.ingestor.poll_once(p))
        loop.close()
        yield c


def demo(client):
    r = client.post("/api/demo/session").json()
    return r["user_id"], {"Authorization": f"Bearer {r['token']}"}


def test_fold_vietnamese():
    assert fold("Ngân hàng Đầu tư") == "ngan hang dau tu"


def test_search_diacritics_and_rank():
    s = MemorySearch()
    sim = SimulatedProvider()
    asyncio.run(s.index(asyncio.run(sim.instruments())))
    hits = asyncio.run(s.search("ngan hang"))
    assert hits and all(h["sector"] == "Banking" for h in hits[:3])
    assert asyncio.run(s.search("vcb"))[0]["symbol"] == "VCB"


def test_tiers_endpoint_matches_code(client):
    j = client.get("/api/tiers").json()
    assert [t["id"] for t in j["tiers"]] == ["free", "pro", "enterprise"]
    assert j["tiers"][1]["popular"] is True
    assert any(r["label"] == "Agent messages / day" for r in j["matrix"])


def test_demo_session_gets_free_and_data(client):
    uid, h = demo(client)
    me = client.get("/api/me", headers=h).json()
    assert me["tier"] == "free" and me["quota"]["limit"] == 10
    snap = client.get("/api/snapshot", headers=h).json()
    assert 0 < len([t for t in snap["ticks"] if t["kind"] == "stock"]) <= 10
    assert snap["hidden_symbols"] > 0


def test_auth_required(client):
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/me", headers={"Authorization": "Bearer a.b.c"}).status_code == 401


def test_chat_degrades_gracefully_and_quota(client):
    uid, h = demo(client)
    r = client.post("/api/chat", json={"message": "Top movers today?"}, headers=h)
    assert r.status_code == 200
    body = r.text
    assert "event: meta" in body and "degraded_llm" in body and "true" in body
    for _ in range(9):
        assert client.post("/api/chat", json={"message": "hi"}, headers=h).status_code == 200
    r = client.post("/api/chat", json={"message": "one more"}, headers=h)
    assert r.status_code == 402 and r.json()["detail"]["error"] == "upgrade_required"


def test_snapshot_builder_mentions_symbol_and_gates_weather():
    ticks = asyncio.run(SimulatedProvider(seed=1).fetch())
    ticks.append({"source": "openmeteo", "symbol": "HANOI.TEMP", "kind": "weather", "price": 22.0, "change": 0,
                  "change_pct": 0, "volume": 0, "ts": time.time(), "extra": {"city": "Hà Nội"}})
    ticks = [t.to_dict() if hasattr(t, "to_dict") else t for t in ticks]
    snap_free, _, _ = llm.build_snapshot("how is FPT?", ticks, TIERS["free"])
    assert "FPT" in snap_free and "HANOI" not in snap_free
    snap_pro, srcs, _ = llm.build_snapshot("how is FPT and the weather?", ticks, TIERS["pro"])
    assert "HANOI.TEMP" in snap_pro and "openmeteo" in srcs


def test_chat_snapshot_respects_symbol_cap(client):
    """Free sees 10 symbols on the board, so the agent must not be grounded on more than those."""
    uid, h = demo(client)
    board = {t["symbol"] for t in client.get("/api/snapshot", headers=h).json()["ticks"]}
    r = client.post("/api/chat", json={"message": "list everything"}, headers=h)
    import json
    meta = json.loads(r.text.split("event: meta\ndata: ")[1].split("\n\n")[0])
    syms = {l.split(" ")[0] for l in meta["snapshot"].splitlines() if not l.startswith("BREADTH")}
    assert syms <= board and len(board) == 10


def test_pro_only_source_gating(client):
    uid, h = demo(client)
    assert client.get("/api/history", params={"source": "openmeteo", "symbol": "X"}, headers=h).status_code == 402


# ----------------------------------------------------------------------- billing state machine
def new_user():
    from app import auth
    return auth.create_demo_user()[0]


def test_trial_purchase_is_idempotent_and_grants_pro(client):
    u = new_user()
    r1 = billing.purchase(u, "apple", "mock:marketmind.pro.monthly:tx1", "marketmind.pro.monthly")
    r2 = billing.purchase(u, "apple", "mock:marketmind.pro.monthly:tx1", "marketmind.pro.monthly")
    assert r1["status"] == "trial" and r1["tier"] == "pro" and r1 == r2
    assert billing.effective_tier(u) == "pro"
    assert any(n["kind"] == "trial_started" for n in db.q("SELECT * FROM notifications WHERE user_id=?", (u,)))


def test_transaction_cannot_be_claimed_by_another_user(client):
    a, b = new_user(), new_user()
    billing.purchase(a, "apple", "mock:marketmind.pro.monthly:txX", "marketmind.pro.monthly")
    with pytest.raises(billing.BillingError):
        billing.purchase(b, "apple", "mock:marketmind.pro.monthly:txX", "marketmind.pro.monthly")


def test_trial_converts_renews_and_notifies(client):
    u = new_user()
    billing.purchase(u, "google", "mock:marketmind.pro.monthly:tx2", "marketmind.pro.monthly")
    # 48h before trial end the reminder is queued once
    now = time.time() + 5.2 * DAY
    assert notif.schedule_time_based(now) >= 1
    n_before = len(db.q("SELECT * FROM notifications WHERE kind='trial_expiring_48h'"))
    notif.schedule_time_based(now)
    assert len(db.q("SELECT * FROM notifications WHERE kind='trial_expiring_48h'")) == n_before  # dedupe
    d = billing.apply_event(u, "renewed", now=time.time() + 7 * DAY)
    assert d["status"] == "active" and d["trial_end"] is None
    assert any(n["kind"] == "renewed" for n in db.q("SELECT * FROM notifications WHERE user_id=?", (u,)))


def test_payment_failure_grace_then_expiry(client):
    u = new_user()
    billing.purchase(u, "apple", "mock:marketmind.pro.monthly:tx3:notrial", "marketmind.pro.monthly")
    exp = billing.get_sub(u)["expires_at"]
    billing.apply_event(u, "payment_failed", now=exp + 1)
    assert billing.effective_tier(u, now=exp + 2 * DAY) == "pro"          # still entitled in grace
    assert billing.effective_tier(u, now=exp + 8 * DAY) == "free"         # grace over
    assert billing.sweep_expirations(now=exp + 8 * DAY) == 1
    assert billing.describe(u, now=exp + 8 * DAY)["status"] == "expired"
    kinds = {n["kind"] for n in db.q("SELECT kind FROM notifications WHERE user_id=?", (u,))}
    assert {"payment_failed", "access_lost"} <= kinds


def test_cancel_keeps_access_until_period_end(client):
    u = new_user()
    billing.purchase(u, "apple", "mock:marketmind.pro.monthly:tx4:notrial", "marketmind.pro.monthly")
    d = billing.apply_event(u, "auto_renew_off")
    assert d["status"] == "cancelled" and d["tier"] == "pro" and "resubscribe_auto_renew" in d["actions"]
    exp = billing.get_sub(u)["expires_at"]
    assert billing.effective_tier(u, now=exp - 1) == "pro"
    assert billing.effective_tier(u, now=exp + 1) == "free"


def test_upgrade_immediate_downgrade_deferred(client):
    u = new_user()
    billing.purchase(u, "apple", "mock:marketmind.pro.monthly:tx5:notrial", "marketmind.pro.monthly")
    d = billing.apply_event(u, "plan_change", product_id="marketmind.pro.yearly")
    assert d["product_id"] == "marketmind.pro.yearly" and d["pending_product"] is None
    d = billing.apply_event(u, "plan_change", product_id="marketmind.pro.monthly")
    assert d["product_id"] == "marketmind.pro.yearly" and d["pending_product"] == "marketmind.pro.monthly"
    d = billing.apply_event(u, "renewed")
    assert d["product_id"] == "marketmind.pro.monthly" and d["pending_product"] is None


def test_only_one_trial_per_account(client):
    u = new_user()
    billing.purchase(u, "apple", "mock:marketmind.pro.monthly:tx6", "marketmind.pro.monthly")
    billing.apply_event(u, "expired")
    d = billing.purchase(u, "apple", "mock:marketmind.pro.monthly:tx7", "marketmind.pro.monthly")
    assert d["status"] == "active"           # not a trial the second time


def test_http_billing_flow_and_apple_notification(client):
    uid, h = demo(client)
    r = client.post("/api/billing/verify", headers=h, json={
        "store": "apple", "receipt": "mock:marketmind.pro.yearly:txA", "product_id": "marketmind.pro.yearly"})
    assert r.status_code == 200 and r.json()["tier"] == "pro"
    assert client.get("/api/me", headers=h).json()["limits"]["messages_per_day"] == 300
    import base64, json
    payload = base64.urlsafe_b64encode(json.dumps({"notificationType": "DID_FAIL_TO_RENEW", "subtype": "GRACE_PERIOD",
                                                    "data": {"originalTransactionId": "txA"}}).encode()).decode().rstrip("=")
    r = client.post("/api/billing/apple/notify", json={"signedPayload": f"x.{payload}.y"})
    assert r.json() == {"handled": True, "event": "payment_failed"}
    assert client.get("/api/billing/subscription", headers=h).json()["status"] == "grace"


def test_marketing_push_requires_opt_in_and_quiet_hours(client):
    u = new_user()
    notif.enqueue(u, "winback", dedupe="w1")
    notif.enqueue(u, "renewed", dedupe="r1", date="x")
    sent = asyncio.run(notif.dispatch_due())
    rows = {r["kind"]: r["sent_at"] for r in db.q("SELECT kind,sent_at FROM notifications WHERE user_id=?", (u,))}
    assert rows["renewed"] > 0 and rows["winback"] == -1      # transactional sent, marketing suppressed (no opt-in)
    assert sent == 1
    import calendar
    ts = lambda s: calendar.timegm(time.strptime(s, "%Y-%m-%d %H:%M"))
    assert notif.in_quiet_hours(ts("2026-01-01 16:30"), 7) is True     # 23:30 ICT
    assert notif.in_quiet_hours(ts("2026-01-01 05:00"), 7) is False    # 12:00 ICT
