"use client";
import { useState } from "react";
import type { TickerHistory } from "@/lib/types";

const W = 400, PRICE_H = 90, VOL_H = 30;

/** Historical data of one ticker inside a chat answer: chart, table, or the raw JSON. */
export default function HistoryCard({ data }: { data: TickerHistory }) {
  const [view, setView] = useState<"chart" | "table" | "json">("chart");
  const [copied, setCopied] = useState(false);
  const c = data.candles;
  const json = JSON.stringify(data, null, 2);
  const label = (t: string) => (data.resolution === "1D" ? t : t.slice(11, 16));

  const copy = () => navigator.clipboard.writeText(json).then(() => { setCopied(true); setTimeout(() => setCopied(false), 1500); }).catch(() => {});

  const min = Math.min(...c.map((x) => x.low)), span = Math.max(...c.map((x) => x.high)) - min || 1;
  const maxVol = Math.max(...c.map((x) => x.volume), 1);
  const step = W / c.length;
  const y = (v: number) => PRICE_H - 3 - ((v - min) / span) * (PRICE_H - 6);
  const line = c.map((x, i) => `${i ? "L" : "M"}${((i + 0.5) * step).toFixed(1)},${y(x.close).toFixed(1)}`).join(" ");

  return (
    <div className="history">
      <div className="row between">
        <span><b>{data.symbol}</b> <span className="muted">{data.resolution === "1D" ? "daily" : "15 min"} · {data.unit}</span></span>
        <div className="seg" role="group" aria-label="History view">
          {(["chart", "table", "json"] as const).map((v) => (
            <button key={v} className={view === v ? "on" : ""} onClick={() => setView(v)}>{v === "json" ? "JSON" : v[0].toUpperCase() + v.slice(1)}</button>
          ))}
        </div>
      </div>
      {view === "chart" && (
        <>
          <svg viewBox={`0 0 ${W} ${PRICE_H + VOL_H}`} width="100%" height={PRICE_H + VOL_H} preserveAspectRatio="none" role="img" aria-label={`${data.symbol} price and volume chart`}>
            {c.map((x, i) => {
              const h = (x.volume / maxVol) * VOL_H;
              return <rect key={x.time} x={i * step + step * 0.15} width={step * 0.7} y={PRICE_H + VOL_H - h} height={h} fill={x.close >= x.open ? "var(--up)" : "var(--down)"} opacity={0.5} />;
            })}
            <path d={line} fill="none" stroke="var(--accent)" strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
          </svg>
          <div className="row between muted" style={{ fontSize: 11 }}><span>{label(c[0].time)}</span><span>line: close · bars: volume</span><span>{label(c[c.length - 1].time)}</span></div>
        </>
      )}
      {view === "table" && (
        <div className="hscroll">
          <table className="tbl">
            <thead><tr><th>{data.resolution === "1D" ? "Date" : "Time"}</th><th>Open</th><th>High</th><th>Low</th><th>Close</th><th>Volume</th></tr></thead>
            <tbody>
              {[...c].reverse().map((x) => (
                <tr key={x.time} className="mono">
                  <td>{label(x.time)}</td><td>{x.open}</td><td>{x.high}</td><td>{x.low}</td>
                  <td className={x.close >= x.open ? "up" : "down"}>{x.close}</td><td>{x.volume.toLocaleString("en-US")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {view === "json" && (
        <>
          <pre className="hscroll">{json}</pre>
          <button className="chip" onClick={copy}>{copied ? "Copied" : "Copy JSON"}</button>
        </>
      )}
    </div>
  );
}
