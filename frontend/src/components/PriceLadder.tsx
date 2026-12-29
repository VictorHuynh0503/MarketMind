"use client";
import { useState } from "react";
import type { Analysis } from "@/lib/types";

const STEPS = [0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20];
const MAX_ROWS = 35;
const n0 = (v: number) => v.toLocaleString("en-US");

/** Selling (left) and buying (right) volume at each price. Long lists are grouped into wider price steps. */
export default function PriceLadder({ data }: { data: Analysis }) {
  const [every, setEvery] = useState(false);
  const levels = data.levels;
  if (!levels.length) return <p className="muted">No trades loaded for this session yet.</p>;

  const range = levels[0].price - levels[levels.length - 1].price;
  const step = levels.length <= MAX_ROWS ? null : STEPS.find((s) => range / s < MAX_ROWS) ?? 50;
  let rows = levels;
  if (step && !every) {
    const grouped = new Map<number, (typeof levels)[number]>();
    for (const l of levels) {
      const price = Math.round(Math.floor(l.price / step + 1e-6) * step * 1000) / 1000;
      const g = grouped.get(price) ?? { price, buy: 0, sell: 0, other: 0, trades: 0, flag: false };
      grouped.set(price, { price, buy: g.buy + l.buy, sell: g.sell + l.sell, other: g.other + l.other, trades: g.trades + l.trades, flag: g.flag || l.flag });
    }
    rows = [...grouped.values()];
  }
  const max = Math.max(...rows.map((r) => Math.max(r.buy, r.sell)), 1);
  const total = (r: (typeof rows)[number]) => r.buy + r.sell + r.other;
  const top = rows.reduce((a, r) => (total(r) > total(a) ? r : a)).price;

  return (
    <>
      {step && (
        <div className="seg" role="group" aria-label="Price detail">
          <button className={every ? "" : "on"} onClick={() => setEvery(false)}>Steps of {step}</button>
          <button className={every ? "on" : ""} onClick={() => setEvery(true)}>Every price ({levels.length})</button>
        </div>
      )}
      <div className="ladder mono">
        <div className="lrow muted"><span>Selling</span><span>Price</span><span>Buying</span></div>
        {rows.map((r) => (
          <div key={r.price} className={`lrow ${r.price === top ? "top" : ""} ${r.flag ? "flag" : ""}`} title={`${n0(total(r))} in ${n0(r.trades)} trades${r.other ? `, ${n0(r.other)} without a side (auction)` : ""}`}>
            <span className="s"><i style={{ width: `${(r.sell / max) * 100}%` }} /><em>{n0(r.sell)}</em></span>
            <b>{r.price}</b>
            <span className="b"><i style={{ width: `${(r.buy / max) * 100}%` }} /><em>{n0(r.buy)}</em></span>
          </div>
        ))}
      </div>
    </>
  );
}
