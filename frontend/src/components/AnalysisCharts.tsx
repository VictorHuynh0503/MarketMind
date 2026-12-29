"use client";
import { useState } from "react";
import type { Analysis, AnalysisBar } from "@/lib/types";

const W = 1000;
const n0 = (v: number) => v.toLocaleString("en-US");
const signed = (v: number) => `${v > 0 ? "+" : ""}${v.toFixed(2)}`;

type Series = { color: string; values: (number | null)[] };

function linePath(values: (number | null)[], x: (i: number) => number, y: (v: number) => number) {
  let pen = false;
  return values.map((v, i) => {
    if (v === null) { pen = false; return ""; }
    const s = `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
    pen = true;
    return s;
  }).join(" ");
}

/** Lines sharing one scale, with optional reference line and anomaly markers on the first series. */
function LineChart({ series, height, marks, reference, digits = 2 }: { series: Series[]; height: number; marks?: boolean[]; reference?: number | null; digits?: number }) {
  const all = series.flatMap((s) => s.values).concat(reference ?? null).filter((v): v is number => v !== null);
  if (all.length < 2) return <p className="muted">No matching index values in this period.</p>;
  const min = Math.min(...all), max = Math.max(...all), span = max - min || 1;
  const n = series[0].values.length;
  const x = (i: number) => ((i + 0.5) / n) * W;
  const y = (v: number) => height - 6 - ((v - min) / span) * (height - 12);
  return (
    <div className="plot" style={{ height }}>
      <svg viewBox={`0 0 ${W} ${height}`} width="100%" height={height} preserveAspectRatio="none" aria-hidden>
        {reference != null && <line x1={0} x2={W} y1={y(reference)} y2={y(reference)} stroke="var(--muted)" strokeDasharray="4 4" vectorEffect="non-scaling-stroke" />}
        {series.map((s) => <path key={s.color} d={linePath(s.values, x, y)} fill="none" stroke={s.color} strokeWidth={1.6} vectorEffect="non-scaling-stroke" />)}
      </svg>
      {marks?.map((m, i) => m && series[0].values[i] !== null && <i key={i} className="mark" style={{ left: `${x(i) / 10}%`, top: y(series[0].values[i]!) }} />)}
      <span className="axis" style={{ top: 0 }}>{max.toFixed(digits)}</span>
      <span className="axis" style={{ bottom: 0 }}>{min.toFixed(digits)}</span>
    </div>
  );
}

function VolumeChart({ bars, height }: { bars: AnalysisBar[]; height: number }) {
  const max = Math.max(...bars.map((b) => Math.max(b.volume, b.normal_volume ?? 0)), 1);
  const w = W / bars.length;
  const h = (v: number) => (v / max) * (height - 10);
  return (
    <div className="plot" style={{ height }}>
      <svg viewBox={`0 0 ${W} ${height}`} width="100%" height={height} preserveAspectRatio="none" aria-hidden>
        {bars.map((b, i) => {
          const x = i * w + w * 0.12, bw = w * 0.76;
          const buy = h(Math.min(b.buy ?? 0, b.volume)), sell = h(Math.min(b.sell ?? 0, b.volume)), rest = Math.max(0, h(b.volume) - buy - sell);
          return (
            <g key={b.ts}>
              <rect x={x} width={bw} y={height - buy} height={buy} fill="var(--up)" opacity={0.8} />
              <rect x={x} width={bw} y={height - buy - sell} height={sell} fill="var(--down)" opacity={0.8} />
              <rect x={x} width={bw} y={height - buy - sell - rest} height={rest} fill="var(--muted)" opacity={0.45} />
              {b.normal_volume !== null && <line x1={x} x2={x + bw} y1={height - h(b.normal_volume)} y2={height - h(b.normal_volume)} stroke="var(--text)" strokeWidth={1.5} vectorEffect="non-scaling-stroke" />}
            </g>
          );
        })}
      </svg>
      {bars.map((b, i) => (b.flags.includes("volume") || b.flags.includes("flow")) && <i key={b.ts} className="mark" style={{ left: `${((i + 0.5) / bars.length) * 100}%`, top: height - h(b.volume) - 5 }} />)}
      <span className="axis" style={{ top: 0 }}>{n0(max)}</span>
    </div>
  );
}

export default function AnalysisCharts({ data, focus }: { data: Analysis; focus: number | null }) {
  const [hover, setHover] = useState<number | null>(null);
  const bars = data.bars;
  const daily = data.resolution === "1D";
  const label = (b: AnalysisBar) => (daily ? b.time : data.days > 1 ? `${b.time.slice(5, 10)} ${b.time.slice(11, 16)}` : b.time.slice(11, 16));
  const focused = focus === null ? -1 : bars.findIndex((b) => b.ts === focus);
  const at = hover ?? (focused >= 0 ? focused : null);
  const b = bars[Math.min(at ?? bars.length - 1, bars.length - 1)];
  const future = data.kind === "future";
  const cursor = at !== null && <div className="cursor" style={{ left: `${((at + 0.5) / bars.length) * 100}%` }} />;

  return (
    <div className="card tcharts">
      <div className="readout mono" aria-live="off">
        <b>{label(b)}</b>
        <span style={{ color: "var(--accent)" }}>{data.symbol} {b.close}</span>
        <span style={{ color: "var(--teal)" }}>{data.index} {b.index ?? "–"}</span>
        <span>spread {b.spread === null ? "–" : `${signed(b.spread)} ${data.spread_unit}`}</span>
        <span>vol {n0(b.volume)}{b.normal_volume !== null && <span className="muted"> (normal {n0(b.normal_volume)})</span>}</span>
        {b.buy !== null && <span><span className="up">buy {n0(b.buy)}</span> · <span className="down">sell {n0(b.sell ?? 0)}</span></span>}
      </div>
      <div
        onMouseMove={(e) => { const r = e.currentTarget.getBoundingClientRect(); setHover(Math.max(0, Math.min(bars.length - 1, Math.floor(((e.clientX - r.left) / r.width) * bars.length)))); }}
        onMouseLeave={() => setHover(null)}
        style={{ position: "relative" }}
      >
        {cursor}
        <h4>{future ? "Price and index" : "Change since the previous close, %"} <small><i style={{ background: "var(--accent)" }} />{data.symbol} <i style={{ background: "var(--teal)" }} />{data.index}</small></h4>
        <LineChart height={150} marks={bars.map((x) => x.flags.includes("price"))} series={[
          { color: "var(--accent)", values: bars.map((x) => (future ? x.close : x.price_pct)) },
          { color: "var(--teal)", values: bars.map((x) => (future ? x.index : x.index_pct)) },
        ]} />
        <h4>Spread to {data.index} <small>{future ? "price − index, points" : `${data.symbol} % change − ${data.index} % change`} · dashed: median</small></h4>
        <LineChart height={110} marks={bars.map((x) => x.flags.includes("spread"))} reference={data.summary.spread_median} series={[{ color: "var(--text)", values: bars.map((x) => x.spread) }]} />
        <h4>Volume per {daily ? "day" : data.resolution.replace("m", " min")} <small><i style={{ background: "var(--up)" }} />buying <i style={{ background: "var(--down)" }} />selling <i style={{ background: "var(--muted)" }} />side unknown · white line: normal</small></h4>
        <VolumeChart bars={bars} height={130} />
      </div>
      <div className="row between muted" style={{ fontSize: 11 }}><span>{label(bars[0])}</span><span>{label(bars[Math.floor(bars.length / 2)])}</span><span>{label(bars[bars.length - 1])}</span></div>
    </div>
  );
}
