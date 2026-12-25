"""Retention notifications: templates, queue (SQLite), scheduler, pluggable senders.

Transactional billing messages bypass quiet hours and marketing opt-in; promotional ones
(quota nudge, win-back) require users.push_marketing = 1 and respect quiet hours.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone, timedelta

import httpx

from .. import db
from ..config import settings

log = logging.getLogger("notifications")
DAY = 86400.0

# kind -> (transactional?, {locale: (title, body)}, deeplink)
TEMPLATES: dict[str, tuple[bool, dict[str, tuple[str, str]], str]] = {
    "trial_started": (True, {
        "en": ("Your 7-day Pro trial is live", "Try asking: “Which stocks moved most today?”"),
        "vi": ("Dùng thử Pro 7 ngày đã bắt đầu", "Thử hỏi: “Cổ phiếu nào biến động mạnh nhất hôm nay?”")}, "app://chat"),
    "trial_value": (False, {
        "en": ("Making the most of Pro?", "Your trial keeps going — ask the agent to compare sectors."),
        "vi": ("Bạn đang tận dụng Pro?", "Hãy nhờ trợ lý so sánh các nhóm ngành.")}, "app://chat"),
    "trial_expiring_48h": (True, {
        "en": ("Your trial ends in 2 days", "You'll be charged {price} on {date}. Manage anytime in Settings."),
        "vi": ("Dùng thử kết thúc sau 2 ngày", "Bạn sẽ bị tính {price} vào {date}. Quản lý bất cứ lúc nào trong Cài đặt.")}, "app://settings/subscription"),
    "trial_expiring_24h": (True, {
        "en": ("Your trial ends tomorrow", "You'll be charged {price} on {date}. Manage anytime in Settings."),
        "vi": ("Dùng thử kết thúc vào ngày mai", "Bạn sẽ bị tính {price} vào {date}. Quản lý bất cứ lúc nào trong Cài đặt.")}, "app://settings/subscription"),
    "renewed": (True, {
        "en": ("Pro renewed — thank you!", "Next renewal: {date}."),
        "vi": ("Đã gia hạn Pro — cảm ơn bạn!", "Kỳ gia hạn tiếp theo: {date}.")}, "app://settings/subscription"),
    "renewal_upcoming": (True, {
        "en": ("Your yearly plan renews in 7 days", "{price} will be charged on {date}."),
        "vi": ("Gói năm sẽ gia hạn sau 7 ngày", "{price} sẽ được tính vào {date}.")}, "app://settings/subscription"),
    "payment_failed": (True, {
        "en": ("We couldn't process your payment", "Update your payment method to keep Pro. Access continues until {date}."),
        "vi": ("Không thể xử lý thanh toán", "Cập nhật phương thức thanh toán để giữ Pro. Quyền truy cập còn đến {date}.")}, "store://payment-methods"),
    "payment_failed_reminder": (True, {
        "en": ("Still need to fix your payment", "Pro access ends on {date} unless payment succeeds."),
        "vi": ("Bạn vẫn cần cập nhật thanh toán", "Quyền truy cập Pro kết thúc vào {date} nếu thanh toán không thành công.")}, "store://payment-methods"),
    "access_lost": (True, {
        "en": ("Pro has ended", "Your watchlists are saved. Resubscribe any time."),
        "vi": ("Pro đã kết thúc", "Danh sách theo dõi vẫn được lưu. Đăng ký lại bất cứ lúc nào.")}, "app://subscribe"),
    "cancel_confirmed": (True, {
        "en": ("Auto-renew is off", "You keep Pro until {date}."),
        "vi": ("Đã tắt tự động gia hạn", "Bạn vẫn dùng Pro đến {date}.")}, "app://settings/subscription"),
    "winback": (False, {
        "en": ("Markets moved while you were away", "Come back to Pro and catch up."),
        "vi": ("Thị trường đã biến động", "Quay lại Pro để cập nhật.")}, "app://subscribe"),
    "quota_nudge": (False, {
        "en": ("2 messages left today", "Pro gives you 300 a day."),
        "vi": ("Còn 2 tin nhắn hôm nay", "Pro cho bạn 300 tin nhắn mỗi ngày.")}, "app://subscribe"),
}


def fmt_date(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%d %b %Y")


def enqueue(user_id: str, kind: str, send_at: float | None = None, dedupe: str | None = None, **vars) -> bool:
    """Queue a notification. Returns False if it was a duplicate."""
    transactional, tpl, deeplink = TEMPLATES[kind]
    u = db.one("SELECT locale FROM users WHERE id=?", (user_id,))
    loc = u["locale"] if u and u["locale"] in tpl else "en"
    title, body = tpl.get(loc, tpl["en"])
    body = body.format(**{"price": "", "date": "", **vars})
    key = dedupe or f"{user_id}:{kind}:{int(time.time())}"
    try:
        db.q("INSERT INTO notifications(user_id,kind,title,body,deeplink,send_at,dedupe_key) VALUES(?,?,?,?,?,?,?)",
             (user_id, kind, title, body, deeplink, send_at or time.time(), key))
        return True
    except Exception:  # unique violation => already queued
        return False


def in_quiet_hours(now: float, utc_offset_h: float = 7.0) -> bool:
    h = (datetime.fromtimestamp(now, tz=timezone.utc) + timedelta(hours=utc_offset_h)).hour
    return h >= 22 or h < 7


class LogSender:
    name = "log"

    async def send(self, push_token: str | None, title: str, body: str, deeplink: str) -> bool:
        log.info("PUSH → %s | %s — %s (%s)", push_token or "<no-token>", title, body, deeplink)
        return True


class FCMSender:
    """FCM HTTP v1 over raw REST. Needs FCM_PROJECT_ID and a short-lived OAuth token in FCM_ACCESS_TOKEN
    (mint it from your service account with google-auth or a sidecar). APNs is reached via FCM."""
    name = "fcm"

    async def send(self, push_token, title, body, deeplink) -> bool:
        import os
        if not push_token:
            return False
        project = os.getenv("FCM_PROJECT_ID", "")
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.post(f"https://fcm.googleapis.com/v1/projects/{project}/messages:send",
                             headers={"Authorization": f"Bearer {os.getenv('FCM_ACCESS_TOKEN', '')}"},
                             json={"message": {"token": push_token, "notification": {"title": title, "body": body},
                                               "data": {"deeplink": deeplink}}})
        return r.status_code == 200


def make_sender():
    import os
    return FCMSender() if os.getenv("FCM_PROJECT_ID") else LogSender()


async def dispatch_due(sender=None, now: float | None = None) -> int:
    """Send everything due. Marketing pushes are deferred out of quiet hours and skipped without opt-in."""
    sender = sender or make_sender()
    now = now or time.time()
    sent = 0
    rows = db.q("SELECT n.*, u.push_token, u.push_marketing FROM notifications n JOIN users u ON u.id=n.user_id "
                "WHERE n.sent_at IS NULL AND n.send_at<=? ORDER BY n.send_at LIMIT 200", (now,))
    for r in rows:
        transactional = TEMPLATES[r["kind"]][0]
        if not transactional:
            if not r["push_marketing"]:
                db.q("UPDATE notifications SET sent_at=-1 WHERE id=?", (r["id"],))   # suppressed
                continue
            if in_quiet_hours(now):
                continue
        ok = await sender.send(r["push_token"], r["title"], r["body"], r["deeplink"])
        db.q("UPDATE notifications SET sent_at=? WHERE id=?", (now if ok else -1, r["id"]))
        sent += int(ok)
    return sent


def schedule_time_based(now: float | None = None) -> int:
    """Scan subscriptions and enqueue time-driven reminders (idempotent via dedupe keys)."""
    now = now or time.time()
    n = 0
    for s in db.q("SELECT * FROM subscriptions WHERE status IN ('trial','active','cancelled','grace')"):
        uid = s["user_id"]
        price = s["price_label"] or ""
        if s["status"] == "trial" and s["trial_end"]:
            end = s["trial_end"]
            if auto := s["auto_renew"]:
                for kind, lead in (("trial_expiring_48h", 2 * DAY), ("trial_expiring_24h", 1 * DAY)):
                    if end - lead <= now < end:
                        n += enqueue(uid, kind, dedupe=f"{uid}:{kind}:{int(end)}", price=price, date=fmt_date(end))
            if s["started_at"] and now >= s["started_at"] + 3 * DAY and now < end:
                n += enqueue(uid, "trial_value", dedupe=f"{uid}:trial_value:{int(s['started_at'])}")
        if s["status"] == "active" and s["auto_renew"] and (s["product_id"] or "").endswith("yearly") and s["expires_at"]:
            if s["expires_at"] - 7 * DAY <= now < s["expires_at"]:
                n += enqueue(uid, "renewal_upcoming", dedupe=f"{uid}:renewal_upcoming:{int(s['expires_at'])}",
                             price=price, date=fmt_date(s["expires_at"]))
        if s["status"] == "grace" and s["grace_until"]:
            for d in (3,):   # reminder on day 3 of grace
                t = s["grace_until"] - (settings.grace_days - d) * DAY
                if t <= now < s["grace_until"]:
                    n += enqueue(uid, "payment_failed_reminder", dedupe=f"{uid}:pfr:{int(s['grace_until'])}",
                                 date=fmt_date(s["grace_until"]))
    # win-back 14 days after expiry (marketing — opt-in enforced at dispatch)
    for s in db.q("SELECT * FROM subscriptions WHERE status='expired' AND expires_at IS NOT NULL"):
        if s["expires_at"] + 14 * DAY <= now < s["expires_at"] + 15 * DAY:
            n += enqueue(s["user_id"], "winback", dedupe=f"{s['user_id']}:winback:{int(s['expires_at'])}")
    return n
