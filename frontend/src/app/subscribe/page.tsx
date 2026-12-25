"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import StoreSheet, { type Store } from "@/components/StoreSheet";
import { api } from "@/lib/api";
import { fmtDate, useSession } from "@/lib/session";
import type { Subscription, TiersPayload } from "@/lib/types";

export default function Subscribe() {
  const { me, refresh, error } = useSession(true);
  const [tiers, setTiers] = useState<TiersPayload | null>(null);
  const [yearly, setYearly] = useState(false);
  const [store, setStore] = useState<Store>("apple");
  const [sheet, setSheet] = useState(false);
  const [done, setDone] = useState<Subscription | null>(null);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    api<TiersPayload>("/api/tiers", { token: null }).then(setTiers).catch(() => {});
    setStore(/android/i.test(navigator.userAgent) ? "google" : "apple");
  }, []);

  const product = yearly ? "marketmind.pro.yearly" : "marketmind.pro.monthly";
  const price = tiers?.products[product]?.price ?? "";
  const trialDays = tiers?.trial_days ?? 7;
  const canTrial = me?.subscription.can_start_trial ?? true;
  const isPro = me?.tier === "pro";

  // ONE tap: the store sheet's confirm button is the only user action. Then verify server-side.
  async function purchase() {
    const tx = Math.random().toString(36).slice(2, 10);
    const receipt = `mock:${product}:${tx}${canTrial ? "" : ":notrial"}`; // real app: signedTransaction JWS / purchaseToken
    const sub = await api<Subscription>("/api/billing/verify", { body: { store, receipt, product_id: product } });
    setSheet(false);
    setDone(sub);
    refresh();
  }

  async function restore() {
    const s = await api<Subscription>("/api/billing/subscription");
    setNote(s.tier === "pro" ? "Purchase restored — you have Pro." : "No active purchases found for this account.");
    refresh();
  }

  if (error) return <main className="wrap" style={{ padding: 32 }}><div className="err">{error}</div></main>;

  if (done) {
    return (
      <main className="wrap" style={{ maxWidth: 520, padding: "56px 16px", textAlign: "center" }}>
        <div style={{ fontSize: 56 }}>🎉</div>
        <h1 style={{ letterSpacing: "-.02em" }}>You're on Pro</h1>
        <p className="muted">
          {done.status === "trial"
            ? `Your ${trialDays}-day trial ends on ${fmtDate(done.trial_end)}. After that you'll be charged ${done.price_label}. Cancel anytime in Settings.`
            : `Active until ${fmtDate(done.expires_at)}. Renews at ${done.price_label}.`}
        </p>
        <div className="row" style={{ justifyContent: "center" }}>
          <Link className="btn primary" href="/demo">Open the playground</Link>
          <Link className="btn" href="/settings">Manage subscription</Link>
        </div>
      </main>
    );
  }

  return (
    <main className="wrap" style={{ maxWidth: 520, padding: "32px 16px 60px" }}>
      <span className="pill pro">Pro</span>
      <h1 style={{ letterSpacing: "-.02em", margin: "8px 0" }}>MarketMind Pro</h1>
      <p className="muted" style={{ marginTop: 0 }}>For investors who want every source, faster refresh and more questions.</p>

      <div className="card" style={{ display: "grid", gap: 12 }}>
        <ul style={{ margin: 0, paddingLeft: 18 }}>
          <li>300 agent messages a day</li><li>All data sources, 1–5 s refresh</li>
          <li>Stocks + weather in one question</li><li>30-day history, 20 alert rules</li>
        </ul>
        <div className="seg" role="group" aria-label="Plan">
          <button className={!yearly ? "on" : ""} onClick={() => setYearly(false)}>Monthly</button>
          <button className={yearly ? "on" : ""} onClick={() => setYearly(true)}>Yearly · save 33%</button>
        </div>
        <div>
          <div style={{ fontSize: 30, fontWeight: 700 }}>{price}</div>
          <div className="muted" style={{ fontSize: 13 }}>
            {canTrial ? `${trialDays}-day free trial, then ${price}. ` : ""}Auto-renews until cancelled. Cancel anytime in your store account.
          </div>
        </div>
        {isPro ? (
          <div className="pill ok" style={{ justifySelf: "start" }}>You already have Pro · <Link href="/settings" style={{ textDecoration: "underline" }}>manage</Link></div>
        ) : (
          <button className="btn primary block" onClick={() => setSheet(true)} disabled={!tiers}>
            {canTrial ? `Start ${trialDays}-day free trial` : `Subscribe · ${price}`}
          </button>
        )}
        <button className="btn ghost" onClick={restore}>Restore purchases</button>
        {note && <div className="muted" style={{ fontSize: 13 }}>{note}</div>}
      </div>

      <div className="row" style={{ marginTop: 14 }}>
        <span className="muted" style={{ fontSize: 12 }}>Simulate store:</span>
        <div className="seg" role="group" aria-label="Store">
          <button className={store === "apple" ? "on" : ""} onClick={() => setStore("apple")}>Apple</button>
          <button className={store === "google" ? "on" : ""} onClick={() => setStore("google")}>Google</button>
        </div>
      </div>
      <p className="muted" style={{ fontSize: 12 }}>
        Payment is charged to your {store === "apple" ? "Apple ID" : "Google Play account"} and renews automatically unless cancelled at least
        24 hours before the period ends. We never see or store your card. <a href="#" style={{ textDecoration: "underline" }}>Terms</a> · <a href="#" style={{ textDecoration: "underline" }}>Privacy</a>
      </p>

      {sheet && (
        <StoreSheet
          store={store}
          title={yearly ? "MarketMind Pro — Yearly" : "MarketMind Pro — Monthly"}
          priceLine={price}
          trialLine={canTrial ? `${trialDays} days free` : undefined}
          onConfirm={purchase}
          onCancel={() => setSheet(false)}
        />
      )}
    </main>
  );
}
