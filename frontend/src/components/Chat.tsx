"use client";
import { useEffect, useRef, useState } from "react";
import { ApiError, chatStream } from "@/lib/api";
import type { TickerHistory, UpgradeInfo } from "@/lib/types";
import HistoryCard from "./HistoryCard";

interface Msg { role: "user" | "assistant"; content: string; history?: TickerHistory; snapshot?: string; asOf?: number; degraded?: boolean }

const SUGGESTIONS = [
  "Show FPT price and volume history for the last 30 days",
  "Lịch sử giá VNINDEX 1 tuần qua",
  "Which stocks are moving most right now, and what do they have in common?",
  "So sánh nhóm ngân hàng và bất động sản hôm nay",
  "Give me a quick market breadth summary",
  "Is FPT outperforming the rest of the board?",
];

/** Tiny markdown subset (bold, bullets, italics) — avoids pulling in a markdown dependency. */
function render(text: string) {
  const inline = (s: string) =>
    s.split(/(\*\*[^*]+\*\*|_[^_]+_)/g).map((p, i) =>
      p.startsWith("**") ? <b key={i}>{p.slice(2, -2)}</b> : p.startsWith("_") && p.endsWith("_") && p.length > 2 ? <em key={i} className="muted">{p.slice(1, -1)}</em> : p);
  const out: React.ReactNode[] = [];
  let bullets: string[] = [];
  const flush = () => { if (bullets.length) { out.push(<ul key={`u${out.length}`}>{bullets.map((b, i) => <li key={i}>{inline(b)}</li>)}</ul>); bullets = []; } };
  text.split("\n").forEach((l, i) => {
    const m = /^\s*[-*•]\s+(.*)$/.exec(l);
    if (m) bullets.push(m[1]); else { flush(); if (l.trim()) out.push(<div key={i}>{inline(l)}</div>); }
  });
  flush();
  return out;
}

export default function Chat(props: {
  prefill: string | null;
  onPrefillUsed: () => void;
  onUpgrade: (u: UpgradeInfo) => void;
  onUsed: () => void;
  remaining: number | null;
  limit: number;
  canMultiSource: boolean;
}) {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => { if (props.prefill) { setInput(props.prefill); props.onPrefillUsed(); } }, [props.prefill]); // eslint-disable-line
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs]);

  async function send(text: string) {
    const t = text.trim();
    if (!t || busy) return;
    setInput("");
    setBusy(true);
    const history = msgs.map((m) => ({ role: m.role, content: m.content }));
    setMsgs((m) => [...m, { role: "user", content: t }, { role: "assistant", content: "" }]);
    const patch = (fn: (m: Msg) => Msg) => setMsgs((all) => all.map((m, i) => (i === all.length - 1 ? fn(m) : m)));
    try {
      await chatStream(t, history, {
        onMeta: (m) => patch((x) => ({ ...x, snapshot: m.snapshot, asOf: m.as_of })),
        onHistory: (h) => patch((x) => ({ ...x, history: h })),
        onToken: (d) => patch((x) => ({ ...x, content: x.content + d })),
        onDone: (d) => patch((x) => ({ ...x, degraded: d.degraded_llm })),
      });
    } catch (e) {
      setMsgs((all) => all.slice(0, -1)); // drop the empty bot bubble
      if (e instanceof ApiError && e.upgrade) props.onUpgrade(e.upgrade);
      else setMsgs((all) => [...all, { role: "assistant", content: "Something went wrong. Please try again." }]);
    } finally {
      setBusy(false);
      props.onUsed();
    }
  }

  const pct = props.limit < 0 || props.remaining === null ? 0 : ((props.limit - props.remaining) / props.limit) * 100;

  return (
    <section className="card chat">
      <div style={{ padding: "12px 14px", borderBottom: "1px solid var(--line)" }}>
        <div className="row between">
          <b>Ask the agent</b>
          <span className="muted" style={{ fontSize: 12 }}>
            {props.limit < 0 ? "Unlimited messages" : `${props.remaining ?? props.limit} / ${props.limit} messages left today`}
          </span>
        </div>
        {props.limit >= 0 && <div className="quota" style={{ marginTop: 8 }}><i style={{ width: `${pct}%` }} /></div>}
      </div>
      <div className="msgs">
        {msgs.length === 0 && (
          <div className="muted">
            <p style={{ marginTop: 0 }}>Answers are grounded in the live board on the left — every reply shows the data it used.</p>
            <div className="chips">{SUGGESTIONS.map((s) => <button key={s} className="chip" onClick={() => send(s)}>{s}</button>)}</div>
          </div>
        )}
        {msgs.map((m, i) => (
          <div key={i} className={`bubble ${m.role === "user" ? "user" : "bot"}`}>
            {m.history && <HistoryCard data={m.history} />}
            {m.role === "assistant" ? (m.content ? render(m.content) : <span className="muted">Analysing live data…</span>) : m.content}
            {m.snapshot && (
              <details>
                <summary>Data used{m.asOf ? ` · as of ${new Date(m.asOf * 1000).toLocaleTimeString()}` : ""}{m.degraded ? " · LLM offline (rule-based fallback)" : ""}</summary>
                <pre>{m.snapshot}</pre>
              </details>
            )}
          </div>
        ))}
        <div ref={endRef} />
      </div>
      <div className="composer">
        <form className="row" onSubmit={(e) => { e.preventDefault(); send(input); }}>
          <input className="text grow" value={input} onChange={(e) => setInput(e.target.value)} placeholder="Ask about the data…" maxLength={2000} />
          <button className="btn primary" disabled={busy || !input.trim()}>{busy ? "…" : "Send"}</button>
        </form>
      </div>
    </section>
  );
}
