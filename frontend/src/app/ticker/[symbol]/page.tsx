"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import AnalysisCharts from "@/components/AnalysisCharts";
import Paywall from "@/components/Paywall";
import PriceLadder from "@/components/PriceLadder";
import { api, ApiError } from "@/lib/api";
import { useSession } from "@/lib/session";
import type { Analysis, UpgradeInfo } from "@/lib/types";

const RANGES = [{ days: 1, label: "Today" }, { days: 7, label: "7 days" }, { days: 30, label: "30 days" }];
const TYPES: Record<string, string> = { spread: "Spread", volume: "Volume spike", price: "Price move", flow: "One-sided", level: "Price level" };
const n0 = (v: number | null) => (v === null ? "–" : v.toLocaleString("en-US"));
const signed = (v: number | null) => (v === null ? "–" : `${v > 0 ? "+" : ""}${v.toFixed(2)}`);
const clock = (ts: number) => new Date(ts * 1000).toLocaleTimeString("en-GB", { timeZone: "Asia/Ho_Chi_Minh" });

export default function TickerPage({ params }: { params: { symbol: string } }) {
  const symbol = decodeURIComponent(params.symbol).toUpperCase();
  const { token, error: sessionError } = useSession(true);
  const [days, setDays] = useState(1);
  const [bucket, setBucket] = useState("5");
  const [data, setData] = useState<Analysis | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [paywall, setPaywall] = useState<UpgradeInfo | null>(null);
  const [focus, setFocus] = useState<number | null>(null);

  useEffect(() => {
    if (!token) return;
    let stop = false;
    let timer: ReturnType<typeof setTimeout>;
    const load = async () => {
      try {
        const r = await api<Analysis>(`/api/analysis/${encodeURIComponent(symbol)}?days=${days}&bucket=${bucket}`, { token });
        if (stop) return;
        setData(r);
        setError(null);
      } catch (e) {
        if (stop) return;
        if (e instanceof ApiError && e.upgrade) { setPaywall(e.upgrade); setDays(1); return; }
        setError(e instanceof ApiError ? String(e.body?.detail ?? e.message) : "Cannot reach the API");
      }
      timer = setTimeout(load, days === 1 ? 5000 : 30_000);
    };
    load();
    return () => { stop = true; clearTimeout(timer); };
  }, [symbol, token, days, bucket]);

  const last = data?.bars[data.bars.length - 1];
  const s = data?.summary;
  const dir = (last?.price_pct ?? 0) > 0 ? "up" : (last?.price_pct ?? 0) < 0 ? "down" : "flat";
  const progress = data?.trades.progress ?? 0;

  return (
    <main className="wrap">
      <div className="row between" style={{ padding: "16px 0", flexWrap: "wrap" }}>
        <div>
          <Link href="/demo" className="muted">← Live board</Link>
          <h2 style={{ margin: "4px 0 0" }}>
            {symbol} {last && <><span className="mono">{last.close}</span> <span className={`mono ${dir}`} style={{ fontSize: 16 }}>{signed(last.price_pct)}%</span></>}
          </h2>
          {data && <span className="muted">{data.name} · {data.unit} · session {data.session}{data.live ? " · live" : ""}</span>}
        </div>
        <div className="row" style={{ flexWrap: "wrap" }}>
          <div className="seg" role="group" aria-label="Period">
            {RANGES.map((r) => <button key={r.days} className={days === r.days ? "on" : ""} onClick={() => { setDays(r.days); setFocus(null); }}>{r.label}</button>)}
          </div>
          {days === 1 && (
            <div className="seg" role="group" aria-label="Interval">
              {["1", "5", "15"].map((b) => <button key={b} className={bucket === b ? "on" : ""} onClick={() => { setBucket(b); setFocus(null); }}>{b} min</button>)}
            </div>
          )}
          <Link className="btn" href={`/demo?ask=${encodeURIComponent(symbol)}`}>Ask the agent</Link>
        </div>
      </div>

      {(error || sessionError) && <div className="err" style={{ marginBottom: 16 }}>{error ?? sessionError}</div>}
      {!data && !error && !sessionError && <p className="muted">Loading {symbol}…</p>}

      {data && s && (
        <>
          <div className="kpis">
            <div className="card"><span className="muted">Spread to {data.index}</span><b className="mono">{signed(s.spread_last)} {data.spread_unit}</b><small className="muted">median {signed(s.spread_median)} · range {signed(s.spread_min)} to {signed(s.spread_max)}</small></div>
            <div className="card"><span className="muted">Volume</span><b className="mono">{n0(s.volume)}</b><small className="muted">{s.volume_vs_normal === null ? "no baseline yet" : `${s.volume_vs_normal}x normal`}</small></div>
            <div className="card"><span className="muted">Buying / selling, latest session</span>
              <b className="mono">{s.buy_share === null ? "–" : <><span className="up">{(s.buy_share * 100).toFixed(1)}%</span> / <span className="down">{(100 - s.buy_share * 100).toFixed(1)}%</span></>}</b>
              <small className="muted">most traded price {s.top_price ?? "–"}</small></div>
            <div className="card"><span className="muted">Highlights</span><b className="mono">{data.anomalies.length}</b><small className="muted">unusual intervals and prices</small></div>
          </div>

          {data.trades.session_volume !== null && progress < 0.98 && (
            <div className="card loading">
              <div className="row between"><span>Loading today&apos;s trades: {Math.round(progress * 100)}%</span><span className="muted">{data.trades.error ?? "Buying and selling figures are partial until this finishes."}</span></div>
              <div className="quota"><i style={{ width: `${progress * 100}%` }} /></div>
            </div>
          )}

          <div className="ticker">
            <AnalysisCharts data={data} focus={focus} />
            <div className="card">
              <h3>Highlights</h3>
              {data.anomalies.length === 0 && <p className="muted">Nothing unusual in this period.</p>}
              <ul className="anoms">
                {data.anomalies.map((a, i) => (
                  <li key={i}>
                    <button className={a.ts !== null && a.ts === focus ? "on" : ""} disabled={a.ts === null} onClick={() => setFocus(a.ts === focus ? null : a.ts)}>
                      <span className={`tag ${a.type}`}>{TYPES[a.type]}</span>
                      <span className="mono muted">{a.time ? (data.resolution === "1D" ? a.time : data.days > 1 ? `${a.time.slice(5, 10)} ${a.time.slice(11, 16)}` : a.time.slice(11, 16)) : a.price}</span>
                      <span>{a.text}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          </div>

          <div className="ticker" style={{ marginBottom: 40 }}>
            <div className="card">
              <h3>Buying and selling at each price <small className="muted">session {data.session}</small></h3>
              <PriceLadder data={data} />
            </div>
            <div className="card">
              <h3>Largest trades <small className="muted">session {data.session}</small></h3>
              <table className="tbl">
                <thead><tr><th>Time</th><th>Price</th><th>Volume</th><th>Side</th></tr></thead>
                <tbody>{data.largest_trades.map((t, i) => (
                  <tr key={i} className="mono"><td>{clock(t.ts)}</td><td>{t.price}</td><td>{n0(t.vol)}</td><td className={t.side === "buy" ? "up" : t.side === "sell" ? "down" : "muted"}>{t.side === "other" ? "auction" : t.side}</td></tr>
                ))}</tbody>
              </table>
              <p className="muted" style={{ fontSize: 12 }}>Buying means the buyer accepted the seller&apos;s price; selling means the seller accepted the buyer&apos;s price. Market information only, not investment advice.</p>
            </div>
          </div>
        </>
      )}
      {paywall && <Paywall info={paywall} onClose={() => setPaywall(null)} />}
    </main>
  );
}
