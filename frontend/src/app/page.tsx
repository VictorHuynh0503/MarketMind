"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, startDemo } from "@/lib/api";
import type { Tier, TiersPayload } from "@/lib/types";

const FEATURES: Record<Tier["id"], string[]> = {
  free: ["10 agent messages a day", "Live board, 10 symbols", "Symbol search", "No signup, no card"],
  pro: ["300 messages a day", "All data sources, 1–5 s refresh", "Stocks + weather in one question", "30-day history · 20 alerts"],
  enterprise: ["Unlimited messages", "Real-time raw stream", "Private connectors · API keys", "SSO, SLA, data in your VPC"],
};

export default function Home() {
  const router = useRouter();
  const [data, setData] = useState<TiersPayload | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [yearly, setYearly] = useState(false);

  useEffect(() => {
    api<TiersPayload>("/api/tiers", { token: null }).then(setData).catch((e) => setErr(String(e.message ?? e)));
  }, []);

  async function tryDemo() {
    setBusy(true);
    try { await startDemo(); router.push("/demo"); } catch (e) { setErr(e instanceof Error ? e.message : "failed"); setBusy(false); }
  }

  return (
    <main className="wrap">
      <section className="hero">
        <h1>Ask your market data <em>anything.</em></h1>
        <p>An AI agent on an open-weight model, wired to live APIs — stocks, weather and more. Every answer shows the data behind it.</p>
        <button className="btn primary" style={{ padding: "13px 26px", fontSize: 16 }} onClick={tryDemo} disabled={busy}>
          {busy ? "Opening demo…" : "Try the live demo — free"}
        </button>
        <div className="muted" style={{ marginTop: 10, fontSize: 13 }}>No account. No card. Takes one tap.</div>
      </section>

      {err && <div className="err">API unreachable: {err}</div>}

      {data && (
        <>
          <div className="row" style={{ justifyContent: "center" }}>
            <div className="seg" role="group" aria-label="Billing period">
              <button className={!yearly ? "on" : ""} onClick={() => setYearly(false)}>Monthly</button>
              <button className={yearly ? "on" : ""} onClick={() => setYearly(true)}>Yearly · save 33%</button>
            </div>
          </div>
          <div className="tiers">
            {data.tiers.map((t) => {
              const price = yearly ? t.price_yearly_usd : t.price_monthly_usd;
              return (
                <div key={t.id} className={`card tier ${t.popular ? "popular" : ""}`}>
                  {t.popular && <span className="badge">Most popular</span>}
                  <h3>{t.label}</h3>
                  <div className="muted">{t.tagline}</div>
                  <div className="price">
                    {t.id === "enterprise" ? "Custom" : price === 0 ? "$0" : `$${price}`}
                    {t.id === "pro" && <small> / {yearly ? "year" : "month"}</small>}
                  </div>
                  {t.id === "pro" && <div className="pill ok" style={{ alignSelf: "flex-start" }}>{t.trial_days}-day free trial</div>}
                  <ul>{FEATURES[t.id].map((f) => <li key={f}>{f}</li>)}</ul>
                  {t.id === "free" && <button className="btn block" onClick={tryDemo} disabled={busy}>{t.cta}</button>}
                  {t.id === "pro" && <Link className="btn primary block" href="/subscribe" style={{ textAlign: "center" }}>{t.cta}</Link>}
                  {t.id === "enterprise" && <a className="btn block" style={{ textAlign: "center" }} href="mailto:sales@marketmind.example?subject=Enterprise">{t.cta}</a>}
                </div>
              );
            })}
          </div>
          <div className="muted" style={{ fontSize: 12, textAlign: "center", marginTop: -12, marginBottom: 24 }}>
            Indicative USD prices. In the iOS/Android app the final, localised price comes from the App Store / Google Play.
          </div>

          <h2 style={{ letterSpacing: "-.02em" }}>Compare plans</h2>
          <div style={{ overflowX: "auto" }}>
            <table className="matrix">
              <thead>
                <tr><th></th>{data.tiers.map((t) => <th key={t.id} className={t.id === "pro" ? "pro-col" : ""}>{t.label}</th>)}</tr>
              </thead>
              <tbody>
                {data.matrix.map((r) => (
                  <tr key={r.label}>
                    <td>{r.label}</td>
                    {data.tiers.map((t) => (
                      <td key={t.id} className={`${t.id === "pro" ? "pro-col" : ""} ${r.values[t.id] === "—" ? "no" : ""}`}>{r.values[t.id]}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      <p className="muted" style={{ fontSize: 12, paddingBottom: 40 }}>
        MarketMind provides market information and analysis, not investment advice. Data may be delayed or simulated.
      </p>
    </main>
  );
}
