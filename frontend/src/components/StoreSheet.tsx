"use client";
import { useState } from "react";

export type Store = "apple" | "google";

/**
 * Stand-in for the native purchase sheet. In the shipped iOS/Android shell this component is replaced
 * by StoreKit 2 `Product.purchase()` / Play Billing `launchBillingFlow()` — the system sheet — and the
 * resulting signed transaction / purchase token is POSTed to /api/billing/verify.
 * The point of the flow: ONE tap (biometric confirm), zero text fields, no card entry in our UI.
 */
export default function StoreSheet(props: {
  store: Store;
  title: string;
  priceLine: string;
  trialLine?: string;
  onConfirm: () => Promise<void>;
  onCancel: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const apple = props.store === "apple";
  return (
    <div className="scrim" style={{ alignItems: "end" }} onClick={props.onCancel} role="dialog" aria-modal="true">
      <div className={`sheet ${apple ? "" : "google"}`} onClick={(e) => e.stopPropagation()}>
        <div className="row between">
          <b>{apple ? " App Store" : "Google Play"}</b>
          <button onClick={props.onCancel} style={{ background: "none", border: 0, color: "inherit", opacity: 0.6 }}>Cancel</button>
        </div>
        <div>
          <div style={{ fontSize: 18, fontWeight: 700 }}>{props.title}</div>
          <div style={{ opacity: 0.7 }}>MarketMind · Subscription</div>
        </div>
        <div>
          {props.trialLine && <div className="line"><span>Free trial</span><b>{props.trialLine}</b></div>}
          <div className="line"><span>Then</span><b>{props.priceLine}</b></div>
          <div className="line"><span>Account</span><span style={{ opacity: 0.7 }}>{apple ? "Apple ID" : "Google account"}</span></div>
        </div>
        {err && <div style={{ color: "#ff6b6b" }}>{err}</div>}
        <button
          className="confirm"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            setErr(null);
            try {
              await props.onConfirm();
            } catch (e) {
              setErr(e instanceof Error ? e.message : "Purchase failed");
              setBusy(false);
            }
          }}
        >
          {busy ? "Processing…" : apple ? "Subscribe with Face ID" : "Subscribe"}
        </button>
        <div style={{ fontSize: 11, opacity: 0.55 }}>
          Simulated sheet (dev build). Renews automatically unless cancelled at least 24 h before the period ends. Manage in your store account settings.
        </div>
      </div>
    </div>
  );
}
