"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import { API, api } from "@/lib/api";
import type { Hit, Tick } from "@/lib/types";
import IndexPanel from "./IndexPanel";
import Sparkline from "./Sparkline";

type Row = Tick & { hist: number[]; flash?: "u" | "d"; n: number };
const INDEX_ORDER = ["VNINDEX", "VN30", "VN100"];
const GROUP_ORDER = ["VN30", "VN100", "Futures", "Stocks", "Weather"];
const groupsOf = (t: Tick): string[] =>
  t.kind === "future" ? ["Futures"] : t.kind === "weather" ? ["Weather"] : (t.extra.groups as string[] | undefined) ?? ["Stocks"];
const key = (t: { source: string; symbol: string }) => `${t.source}:${t.symbol}`;

export default function Board(props: {
  token: string;
  selected: string | null;
  onSelect: (symbol: string, kind: string) => void;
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
  const [index, setIndex] = useState("VNINDEX");
  const [group, setGroup] = useState("VN30");
  const [now, setNow] = useState(() => Date.now());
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

  useEffect(() => {
    const h = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(h);
  }, []);

  // instrument names for the board come from the search index
  useEffect(() => {
    api<{ hits: Hit[] }>("/api/search?q=&limit=200", { token: props.token })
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

  const quotes = useMemo(() => Object.values(rows).filter((r) => r.kind !== "index"), [rows]);
  const groups = GROUP_ORDER.filter((g) => quotes.some((r) => groupsOf(r).includes(g)));
  const activeGroup = groups.includes(group) ? group : groups[0];
  const list = useMemo(() => {
    const all = quotes.filter((r) => groupsOf(r).includes(activeGroup));
    return all.sort((a, b) => (sortBy === "symbol" ? a.symbol.localeCompare(b.symbol) : Math.abs(b.change_pct) - Math.abs(a.change_pct)));
  }, [quotes, activeGroup, sortBy]);

  const indices = Object.values(rows).filter((r) => r.kind === "index").sort((a, b) => INDEX_ORDER.indexOf(a.symbol) - INDEX_ORDER.indexOf(b.symbol));
  const activeIndex = indices.find((r) => r.symbol === index) ?? indices[0];
  const ago = lastTs ? Math.max(0, Math.round(now / 1000 - lastTs)) : null;

  return (
    <section className="card board">
      <div className="head">
        <div className="row between">
          <div className="row">
            <span className={`live ${live ? "" : "off"}`} />
            <b>Live board</b>
            <span className="muted" style={{ fontSize: 12 }}>
              {live ? `streaming · updates every ${interval ?? "…"}s` : "reconnecting…"}{ago !== null && ` · last change ${ago < 120 ? `${ago}s` : `${Math.round(ago / 60)} min`} ago`}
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
                <button key={h.id} onClick={() => { props.onSelect(h.symbol, h.kind); setHits([]); setQ(""); }}>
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
      {indices.length > 1 && (
        <div className="indices">
          {indices.map((t) => (
            <button key={t.symbol} className={`chip ${t === activeIndex ? "on" : ""}`} onClick={() => setIndex(t.symbol)}>
              {t.symbol} <span className={`mono ${t.change > 0 ? "up" : t.change < 0 ? "down" : "flat"}`}>{t.change_pct > 0 ? "+" : ""}{t.change_pct.toFixed(2)}%</span>
            </button>
          ))}
        </div>
      )}
      {activeIndex && <IndexPanel key={key(activeIndex)} tick={activeIndex} token={props.token} />}
      {groups.length > 1 && (
        <div className="chips groups">
          {groups.map((g) => <button key={g} className={`chip ${g === activeGroup ? "on" : ""}`} onClick={() => setGroup(g)}>{g}</button>)}
        </div>
      )}
      <div className="scroll">
        <table className="tbl">
          <thead>
            <tr><th>Symbol</th><th>Price</th><th>Chg %</th><th className="hide-sm">Volume</th><th className="hide-sm">Trend</th></tr>
          </thead>
          <tbody>
            {list.map((r) => {
              const dir = r.change_pct > 0 ? "up" : r.change_pct < 0 ? "down" : "flat";
              const arrow = r.change_pct > 0 ? "▲" : r.change_pct < 0 ? "▼" : "■"; // not colour-only (a11y)
              const isQuote = r.kind !== "weather";
              return (
                <tr key={key(r)} className={props.selected === r.symbol ? "sel" : ""} onClick={() => props.onSelect(r.symbol, r.kind)}>
                  <td><span className="sym">{r.symbol}</span><span className="nm">{names[r.symbol] ?? (r.extra.city as string) ?? r.source}</span></td>
                  <td key={r.n} className={`mono ${r.flash === "u" ? "fu" : r.flash === "d" ? "fd" : ""}`}>
                    {isQuote ? r.price.toFixed(2) : `${r.price.toFixed(1)}°C`}
                  </td>
                  <td className={`mono ${dir}`}>{isQuote ? `${arrow} ${r.change_pct > 0 ? "+" : ""}${r.change_pct.toFixed(2)}%` : <span className="muted">{r.source}</span>}</td>
                  <td className="mono muted hide-sm">{isQuote ? Math.round(r.volume).toLocaleString() : "—"}</td>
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
