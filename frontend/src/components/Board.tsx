"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import { API, api } from "@/lib/api";
import type { Hit, Tick } from "@/lib/types";
import Sparkline from "./Sparkline";

type Row = Tick & { hist: number[]; flash?: "u" | "d"; n: number };
const key = (t: { source: string; symbol: string }) => `${t.source}:${t.symbol}`;

export default function Board(props: {
  token: string;
  selected: string | null;
  onSelect: (symbol: string) => void;
  onLockedSearch: () => void;
}) {
  const [rows, setRows] = useState<Record<string, Row>>({});
  const [live, setLive] = useState(false);
  const [interval, setIntervalS] = useState<number | null>(null);
  const [lastTs, setLastTs] = useState<number | null>(null);
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<Hit[]>([]);
  const [locked, setLocked] = useState(0);
  const [names, setNames] = useState<Record<string, string>>({});
  const [sortBy, setSortBy] = useState<"symbol" | "change_pct">("symbol");
  const boxRef = useRef<HTMLDivElement>(null);

  // --- live stream (SSE) --------------------------------------------------
  useEffect(() => {
    const es = new EventSource(`${API}/api/stream?token=${encodeURIComponent(props.token)}`);
    es.onopen = () => setLive(true);
    es.onerror = () => setLive(false);
    es.addEventListener("hello", (e) => setIntervalS(JSON.parse((e as MessageEvent).data).interval_s));
    es.addEventListener("ticks", (e) => {
      const ticks: Tick[] = JSON.parse((e as MessageEvent).data);
      setLastTs(Math.max(...ticks.map((t) => t.ts), 0) || null);
      setRows((prev) => {
        const next = { ...prev };
        for (const t of ticks) {
          const old = next[key(t)];
          const hist = [...(old?.hist ?? []), t.price].slice(-40);
          next[key(t)] = { ...t, hist, n: (old?.n ?? 0) + 1, flash: old ? (t.price > old.price ? "u" : t.price < old.price ? "d" : undefined) : undefined };
        }
        return next;
      });
    });
    return () => es.close();
  }, [props.token]);

  // instrument names for the board come from the search index
  useEffect(() => {
    api<{ hits: Hit[] }>("/api/search?q=&limit=50", { token: props.token })
      .then((r) => setNames(Object.fromEntries(r.hits.map((h) => [h.symbol, h.name]))))
      .catch(() => {});
  }, [props.token]);

  // --- search (Meilisearch-backed) ---------------------------------------------
  useEffect(() => {
    if (!q.trim()) { setHits([]); setLocked(0); return; }
    const h = setTimeout(() => {
      api<{ hits: Hit[]; locked_hits: number }>(`/api/search?q=${encodeURIComponent(q)}&limit=8`, { token: props.token })
        .then((r) => { setHits(r.hits); setLocked(r.locked_hits); })
        .catch(() => {});
    }, 180);
    return () => clearTimeout(h);
  }, [q, props.token]);

  useEffect(() => {
    const close = (e: MouseEvent) => { if (!boxRef.current?.contains(e.target as Node)) setHits([]); };
    document.addEventListener("click", close);
    return () => document.removeEventListener("click", close);
  }, []);

  const list = useMemo(() => {
    const all = Object.values(rows);
    return all.sort((a, b) => (sortBy === "symbol" ? a.symbol.localeCompare(b.symbol) : Math.abs(b.change_pct) - Math.abs(a.change_pct)));
  }, [rows, sortBy]);

  const ago = lastTs ? Math.max(0, Math.round(Date.now() / 1000 - lastTs)) : null;

  return (
    <section className="card board">
      <div className="head">
        <div className="row between">
          <div className="row">
            <span className={`live ${live ? "" : "off"}`} />
            <b>Live board</b>
            <span className="muted" style={{ fontSize: 12 }}>
              {live ? `streaming · updates every ${interval ?? "…"}s` : "reconnecting…"}{ago !== null && ` · last tick ${ago}s ago`}
            </span>
          </div>
          <div className="seg" role="group" aria-label="Sort">
            <button className={sortBy === "symbol" ? "on" : ""} onClick={() => setSortBy("symbol")}>A–Z</button>
            <button className={sortBy === "change_pct" ? "on" : ""} onClick={() => setSortBy("change_pct")}>Movers</button>
          </div>
        </div>
        <div style={{ position: "relative" }} ref={boxRef}>
          <input className="text" placeholder="Search symbol or name — try “ngan hang”, “FPT”, “energy”…" value={q} onChange={(e) => setQ(e.target.value)} />
          {(hits.length > 0 || locked > 0) && q && (
            <div className="dd">
              {hits.map((h) => (
                <button key={h.id} onClick={() => { props.onSelect(h.symbol); setHits([]); setQ(""); }}>
                  <b>{h.symbol}</b><span className="muted" style={{ fontSize: 12 }}>{h.name} · {h.exchange} · {h.sector}</span>
                </button>
              ))}
              {locked > 0 && (
                <button onClick={props.onLockedSearch}>
                  <span>🔒</span><span className="muted">{locked} more result{locked > 1 ? "s" : ""} from Pro sources</span>
                </button>
              )}
            </div>
          )}
        </div>
      </div>
      <div className="scroll">
        <table className="tbl">
          <thead>
            <tr><th>Symbol</th><th>Price</th><th>Chg %</th><th className="hide-sm">Volume</th><th className="hide-sm">Trend</th></tr>
          </thead>
          <tbody>
            {list.map((r) => {
              const dir = r.change_pct > 0 ? "up" : r.change_pct < 0 ? "down" : "flat";
              const arrow = r.change_pct > 0 ? "▲" : r.change_pct < 0 ? "▼" : "■"; // not colour-only (a11y)
              const isStock = r.kind === "stock";
              return (
                <tr key={key(r)} className={props.selected === r.symbol ? "sel" : ""} onClick={() => props.onSelect(r.symbol)}>
                  <td><span className="sym">{r.symbol}</span><span className="nm">{names[r.symbol] ?? (r.extra.city as string) ?? r.source}</span></td>
                  <td key={r.n} className={`mono ${r.flash === "u" ? "fu" : r.flash === "d" ? "fd" : ""}`}>
                    {isStock ? r.price.toFixed(2) : `${r.price.toFixed(1)}°C`}
                  </td>
                  <td className={`mono ${dir}`}>{isStock ? `${arrow} ${r.change_pct > 0 ? "+" : ""}${r.change_pct.toFixed(2)}%` : <span className="muted">{r.source}</span>}</td>
                  <td className="mono muted hide-sm">{isStock ? Math.round(r.volume).toLocaleString() : "—"}</td>
                  <td className="hide-sm"><Sparkline points={r.hist} up={r.change_pct >= 0} /></td>
                </tr>
              );
            })}
            {list.length === 0 && (<tr><td colSpan={5} className="muted" style={{ textAlign: "center", padding: 28 }}>Waiting for the first tick…</td></tr>)}
          </tbody>
        </table>
      </div>
    </section>
  );
}
