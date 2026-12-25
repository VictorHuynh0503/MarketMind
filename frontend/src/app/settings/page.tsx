"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import StoreSheet, { type Store } from "@/components/StoreSheet";
import { api } from "@/lib/api";
import { fmtDate, useSession } from "@/lib/session";
import type { PushItem, Subscription } from "@/lib/types";

const STATUS: Record<string, { label: string; cls: string }> = {
  none: { label: "No subscription", cls: "" },
  trial: { label: "Free trial", cls: "ok" },
  active: { label: "Active", cls: "ok" },
  grace: { label: "Payment issue — grace period", cls: "warn" },
  cancelled: { label: "Cancelled — access until period end", cls: "warn" },
  expired: { label: "Expired", cls: "bad" },
};
const NAME = (p?: string) => (p?.endsWith("yearly") ? "Pro · Yearly" : p?.endsWith("monthly") ? "Pro · Monthly" : "Free");

export default function Settings() {
  const { me, refresh, error } = useSession(true);
  const [push, setPush] = useState<PushItem[]>([]);
  const [mock, setMock] = useState(false);
  const [sheet, setSheet] = useState<null | "upgrade" | "downgrade">(null);
  const [cancel, setCancel] = useState(false);
  const [busy, setBusy] = useState(false);
  const [marketing, setMarketing] = useState(false);

  const loadPush = useCallback(() => api<{ items: PushItem[] }>("/api/notifications").then((r) => setPush(r.items)).catch(() => {}), []);
  useEffect(() => {
    api<{ billing_mode: string }>("/api/health", { token: null }).then((h) => setMock(h.billing_mode === "mock")).catch(() => {});
  }, []);
  useEffect(() => { if (me) loadPush(); }, [me, loadPush]);

  if (error) return <main className="wrap" style={{ padding: 32 }}><div className="err">{error}</div></main>;
  if (!me) return <main className="wrap" style={{ padding: 32 }}><p className="muted">Loading…</p></main>;

  const s: Subscription = me.subscription;
  const st = STATUS[s.status] ?? STATUS.none;
  const store: Store = s.store === "google" ? "google" : "apple";
  const has = (a: string) => s.actions.includes(a);

  async function dev(body: { event?: string; product_id?: string; advance_days?: number }) {
    setBusy(true);
    try { await api("/api/billing/dev/event", { body }); await refresh(); await loadPush(); } finally { setBusy(false); }
  }
  async function toggleMarketing(v: boolean) {
    setMarketing(v);
    await api("/api/devices", { body: { push_token: "web-demo-token", locale: "en", push_marketing: v } }).catch(() => {});
  }

  return (
    <main className="wrap" style={{ padding: "24px 16px 60px" }}>
      <h1 style={{ letterSpacing: "-.02em", marginTop: 0 }}>Settings</h1>
      <div className="grid2">
        <div style={{ display: "grid", gap: 16 }}>
          <section className="card" style={{ display: "grid", gap: 14 }}>
            <div className="row between">
              <h3 style={{ margin: 0 }}>Subscription</h3>
              <span className={`pill ${st.cls}`}>{st.label}</span>
            </div>
            <dl className="kv" style={{ margin: 0 }}>
              <dt>Plan</dt><dd><b>{NAME(s.product_id)}</b> <span className={`pill ${me.tier}`}>{me.limits.label}</span></dd>
              {s.price_label && (<><dt>Price</dt><dd>{s.price_label}</dd></>)}
              {s.status === "grace" ? (<><dt>Access until</dt><dd>{fmtDate(s.grace_until)}</dd></>) :
                s.status === "trial" ? (<><dt>Trial ends</dt><dd>{fmtDate(s.trial_end)}{s.auto_renew ? ` · then ${s.price_label}` : " · will not renew"}</dd></>) :
                s.expires_at ? (<><dt>{s.auto_renew ? "Renews on" : "Access until"}</dt><dd>{fmtDate(s.expires_at)}</dd></>) : null}
              {s.pending_product && (<><dt>Scheduled change</dt><dd>Switches to {NAME(s.pending_product)} on {fmtDate(s.expires_at)}</dd></>)}
              {s.store && (<><dt>Billed via</dt><dd>{s.store === "apple" ? "Apple App Store" : "Google Play"}</dd></>)}
              <dt>Messages today</dt><dd>{me.quota.limit < 0 ? "Unlimited" : `${me.quota.used} / ${me.quota.limit}`}</dd>
            </dl>

            {s.status === "grace" && (
              <div className="err" style={{ borderColor: "#6b4a10", background: "#2a1f0a", color: "#ffd699" }}>
                We couldn't charge your payment method. Update it in your store account to keep Pro.{" "}
                <a href={s.manage_url} target="_blank" rel="noreferrer" style={{ textDecoration: "underline" }}>Fix payment</a>
              </div>
            )}

            <div className="row" style={{ flexWrap: "wrap" }}>
              {(has("subscribe") || has("resubscribe")) && <Link className="btn primary" href="/subscribe">{has("resubscribe") ? "Resubscribe" : "Start free trial"}</Link>}
              {has("upgrade_yearly") && <button className="btn primary" onClick={() => setSheet("upgrade")}>Upgrade to Yearly</button>}
              {has("downgrade_monthly") && !s.pending_product && <button className="btn" onClick={() => setSheet("downgrade")}>Downgrade to Monthly</button>}
              {has("resubscribe_auto_renew") && <button className="btn primary" disabled={busy || !mock} onClick={() => dev({ event: "auto_renew_on" })} title={mock ? "" : "Done in the store"}>Turn auto-renew back on</button>}
              {has("cancel") && <button className="btn danger" onClick={() => setCancel(true)}>Cancel subscription</button>}
              {has("contact_enterprise") && <a className="btn ghost" href="mailto:sales@marketmind.example?subject=Enterprise">Need Enterprise?</a>}
            </div>
            <div className="muted" style={{ fontSize: 12 }}>
              Upgrades apply immediately (the store prorates). Downgrades take effect at the end of the current period. Cancelling keeps access until then.
            </div>
          </section>

          <section className="card" style={{ display: "grid", gap: 10 }}>
            <h3 style={{ margin: 0 }}>Notifications</h3>
            <label className="row" style={{ cursor: "pointer" }}>
              <input type="checkbox" checked={marketing} onChange={(e) => toggleMarketing(e.target.checked)} />
              <span>Tips, win-back and usage nudges <span className="muted">(opt-in)</span></span>
            </label>
            <div className="muted" style={{ fontSize: 12 }}>Billing messages (renewal, payment failed, trial ending) are always on.</div>
          </section>
        </div>

        <div style={{ display: "grid", gap: 16 }}>
          <section className="card" style={{ display: "grid", gap: 10 }}>
            <div className="row between"><h3 style={{ margin: 0 }}>Push inbox</h3><button className="btn ghost" onClick={loadPush}>Refresh</button></div>
            {push.length === 0 && <div className="muted">Nothing yet. Start a trial to see lifecycle notifications appear here.</div>}
            {push.map((n) => (
              <div className="push" key={n.id}>
                <div className="ico" />
                <div><b>{n.title}</b><span>{n.body}</span>
                  <div className="muted" style={{ fontSize: 11, marginTop: 2 }}>{n.kind}{n.sent_at === -1 ? " · suppressed (no opt-in)" : n.sent_at ? " · sent" : " · queued"}</div>
                </div>
              </div>
            ))}
          </section>

          {mock && (
            <section className="card" style={{ display: "grid", gap: 10, borderStyle: "dashed" }}>
              <h3 style={{ margin: 0 }}>Dev: simulate store events</h3>
              <div className="muted" style={{ fontSize: 13 }}>
                Stand-ins for Apple / Google server notifications (disabled when BILLING_MODE ≠ mock). Time travel runs the same schedulers the server runs every minute.
              </div>
              <div className="chips">
                <button className="chip" disabled={busy || s.status === "none"} onClick={() => dev({ advance_days: 5.2 })}>⏩ +5.2 days (trial reminders)</button>
                <button className="chip" disabled={busy || s.status === "none"} onClick={() => dev({ event: "renewed", advance_days: 7 })}>Renewal succeeds</button>
                <button className="chip" disabled={busy || s.status === "none"} onClick={() => dev({ event: "payment_failed" })}>Payment fails</button>
                <button className="chip" disabled={busy || s.status === "none"} onClick={() => dev({ advance_days: 3 })}>⏩ +3 days (grace reminder)</button>
                <button className="chip" disabled={busy || s.status === "none"} onClick={() => dev({ event: "auto_renew_off" })}>Cancelled in store</button>
                <button className="chip" disabled={busy || s.status === "none"} onClick={() => dev({ event: "expired" })}>Expire now</button>
              </div>
            </section>
          )}
        </div>
      </div>

      {sheet && (
        <StoreSheet
          store={store}
          title={sheet === "upgrade" ? "Upgrade to MarketMind Pro — Yearly" : "Switch to MarketMind Pro — Monthly"}
          priceLine={sheet === "upgrade" ? "$79.99/yr (prorated credit applied)" : "$9.99/mo, from the next period"}
          onConfirm={async () => {
            // native app: StoreKit purchase in the same subscription group / Play replacement mode, store notifies us.
            await api("/api/billing/dev/event", { body: { event: "plan_change", product_id: sheet === "upgrade" ? "marketmind.pro.yearly" : "marketmind.pro.monthly" } });
            setSheet(null);
            await refresh();
          }}
          onCancel={() => setSheet(null)}
        />
      )}

      {cancel && (
        <div className="scrim" onClick={() => setCancel(false)} role="dialog" aria-modal="true">
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <h3>Cancel Pro?</h3>
            <p className="muted" style={{ margin: 0 }}>
              You'll keep Pro until <b style={{ color: "var(--text)" }}>{fmtDate(s.expires_at)}</b>. Your watchlists and history stay saved.
              Subscriptions are managed by {store === "apple" ? "Apple" : "Google Play"}, so we'll take you to your store subscriptions page.
            </p>
            <a className="btn danger block" style={{ textAlign: "center" }} href={s.manage_url} target="_blank" rel="noreferrer">
              Open {store === "apple" ? "App Store" : "Google Play"} subscriptions
            </a>
            <button className="btn ghost" onClick={() => setCancel(false)}>Keep Pro</button>
            <div className="muted" style={{ fontSize: 12 }}>Deleting your MarketMind account does not cancel the store subscription.</div>
          </div>
        </div>
      )}
    </main>
  );
}
