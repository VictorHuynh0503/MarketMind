"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { Tick } from "@/lib/types";

type Point = { ts: number; value: number };
const SESSIONS: Record<string, string> = { ATO: "Opening auction", LO: "Continuous trading", ATC: "Closing auction" };
const W = 600, H = 90;
const time = (ts: number) => new Date(ts * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Ho_Chi_Minh" });

/** Index value (live, from the stream) with the stored intraday chart. */
export default function IndexPanel({ tick, token }: { tick: Tick; token: string }) {
  const [stored, setStored] = useState<Point[]>([]);

  useEffect(() => {
    const load = () => api<{ points: Point[] }>(`/api/index/${tick.symbol}`, { token }).then((r) => setStored(r.points)).catch(() => {});
    load();
    const h = setInterval(load, 60_000);
    return () => clearInterval(h);
  }, [tick.symbol, token]);

  const lastStored = stored[stored.length - 1];
  const points = !lastStored || tick.ts > lastStored.ts ? [...stored, { ts: tick.ts, value: tick.price }] : stored;
  const ref = Number(tick.extra.ref) || tick.price;
  const session = String(tick.extra.session ?? "");
  const dir = tick.change > 0 ? "up" : tick.change < 0 ? "down" : "flat";
  const sign = tick.change > 0 ? "+" : "";

  const values = [...points.map((p) => p.value), ref];
  const min = Math.min(...values), span = Math.max(...values) - min || 1;
  const t0 = points[0].ts, dur = points[points.length - 1].ts - t0 || 1;
  const y = (v: number) => H - 4 - ((v - min) / span) * (H - 8);
  const path = points.map((p, i) => `${i ? "L" : "M"}${(((p.ts - t0) / dur) * W).toFixed(1)},${y(p.value).toFixed(1)}`).join(" ");

  return (
    <div className="index">
      <div className="row between">
        <div>
          <b>{tick.symbol}</b> <span className="mono" style={{ fontSize: 20, fontWeight: 700 }}>{tick.price.toFixed(2)}</span>{" "}
          <span className={`mono ${dir}`}>{sign}{tick.change.toFixed(2)} ({sign}{tick.change_pct.toFixed(2)}%)</span>
        </div>
        <span className="muted" style={{ fontSize: 12 }}>
          <span className="up">▲ {String(tick.extra.advances ?? "–")}</span> · ■ {String(tick.extra.unchanged ?? "–")} · <span className="down">▼ {String(tick.extra.declines ?? "–")}</span>
          {session && ` · ${SESSIONS[session] ?? `Session ${session}`}`}
        </span>
      </div>
      {points.length > 1 && (
        <>
          <svg viewBox={`0 0 ${W} ${H}`} width="100%" height={H} preserveAspectRatio="none" role="img" aria-label={`${tick.symbol} intraday chart`}>
            <line x1={0} x2={W} y1={y(ref)} y2={y(ref)} stroke="var(--muted)" strokeDasharray="4 4" strokeWidth={1} vectorEffect="non-scaling-stroke" />
            <path d={path} fill="none" stroke={tick.change >= 0 ? "var(--up)" : "var(--down)"} strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
          </svg>
          <div className="row between muted" style={{ fontSize: 11 }}>
            <span>{time(t0)}</span><span>dashed line: previous close {ref.toFixed(2)}</span><span>{time(points[points.length - 1].ts)}</span>
          </div>
        </>
      )}
    </div>
  );
}
