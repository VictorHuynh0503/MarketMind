"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import Board from "@/components/Board";
import Chat from "@/components/Chat";
import Paywall from "@/components/Paywall";
import { api } from "@/lib/api";
import { useSession } from "@/lib/session";
import type { UpgradeInfo } from "@/lib/types";

const LOCKED = [
  { label: "Alerts & webhooks", feature: "alerts", tier: "pro" },
  { label: "Weather + stocks in one question", feature: "weather", tier: "pro" },
  { label: "30-day history", feature: "history", tier: "pro" },
  { label: "API key access", feature: "api", tier: "enterprise" },
];

export default function Demo() {
  const { me, token, error, refresh } = useSession(true);
  const [selected, setSelected] = useState<string | null>(null);
  const router = useRouter();
  const [prefill, setPrefill] = useState<string | null>(null);
  const [paywall, setPaywall] = useState<Partial<UpgradeInfo> & { feature: string; required_tier: string } | null>(null);

  const [feed, setFeed] = useState<{ name: string; state: string } | null>(null);

  const ask = (sym: string) => { setSelected(sym); setPrefill(`Analyse ${sym}: how is it moving versus the market right now?`); };

  // "Ask the agent" on a ticker page links here with ?ask=SYMBOL
  useEffect(() => {
    const sym = new URLSearchParams(window.location.search).get("ask");
    if (sym) ask(sym);
  }, []);

  useEffect(() => {
    const load = () => api<{ providers: { name: string; state: string }[] }>("/api/health")
      .then((r) => setFeed(r.providers.find((p) => p.name === "iboard") ?? r.providers.find((p) => p.name === "simulated") ?? null))
      .catch(() => {});
    load();
    const h = setInterval(load, 15_000);
    return () => clearInterval(h);
  }, []);

  if (error) return <main className="wrap" style={{ padding: 32 }}><div className="err">Cannot reach the API: {error}. Is the backend running on port 8080?</div></main>;
  if (!me || !token) return <main className="wrap" style={{ padding: 32 }}><p className="muted">Starting your demo session…</p></main>;

  const select = (sym: string, kind: string) => {
    if (feed?.name === "iboard" && (kind === "stock" || kind === "future")) router.push(`/ticker/${encodeURIComponent(sym)}`);
    else ask(sym);
  };

  return (
    <main className="wrap">
      <div className="row between" style={{ padding: "16px 0 0", flexWrap: "wrap" }}>
        <div className="row">
          <h2 style={{ margin: 0, letterSpacing: "-.02em" }}>Demo playground</h2>
          <span className={`pill ${me.tier}`}>{me.limits.label}</span>
          {feed && (feed.name === "simulated"
            ? <span className="pill" title="Not real quotes">Simulated data</span>
            : <span className={`pill ${feed.state === "ok" ? "ok" : "warn"}`} title="Stock prices in thousands of VND">{feed.state === "ok" ? "Real data · SSI iBoard" : "SSI iBoard unavailable · last stored data"}</span>)}
        </div>
        <div className="row">
          <div className="chips">
            {LOCKED.map((l) => (
              <button key={l.feature} className="chip lock" onClick={() => setPaywall({ feature: l.feature, required_tier: l.tier })}>{l.label}</button>
            ))}
          </div>
          {me.tier === "free" && <Link href="/subscribe" className="btn primary">Go Pro</Link>}
        </div>
      </div>
      <div className="demo">
        <Board token={token} selected={selected} onSelect={select} onLockedSearch={() => setPaywall({ feature: "weather", required_tier: "pro", detail: "Search results from Pro data sources are locked on the Free plan." })} />
        <Chat
          prefill={prefill}
          onPrefillUsed={() => setPrefill(null)}
          onUpgrade={setPaywall}
          onUsed={refresh}
          remaining={me.quota.remaining}
          limit={me.quota.limit}
          canMultiSource={me.limits.max_symbols < 0 || me.tier !== "free"}
        />
      </div>
      {paywall && <Paywall info={{ detail: "", ...paywall }} onClose={() => setPaywall(null)} />}
    </main>
  );
}
