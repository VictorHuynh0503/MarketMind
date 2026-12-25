"use client";
import Link from "next/link";
import type { UpgradeInfo } from "@/lib/types";

const COPY: Record<string, string> = {
  messages: "You've used today's free messages.",
  alerts: "Alerts notify you when your conditions are met.",
  weather: "Combine weather and other sources with stocks in one question.",
  history: "Pro keeps 30 days of history (Free: 1 day).",
  api: "API keys are part of the Enterprise plan.",
};

export default function Paywall({ info, onClose }: { info: UpgradeInfo | { feature: string; required_tier: string; detail?: string }; onClose: () => void }) {
  const key = info.feature.split(":")[0];
  const enterprise = info.required_tier === "enterprise";
  return (
    <div className="scrim" onClick={onClose} role="dialog" aria-modal="true">
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <span className={`pill ${enterprise ? "enterprise" : "pro"}`}>{enterprise ? "Enterprise" : "Pro"} feature</span>
        <h3>{enterprise ? "Talk to us about Enterprise" : "Unlock this with Pro"}</h3>
        <p className="muted" style={{ margin: 0 }}>
          {info.detail || COPY[key] || "This feature isn't included in your current plan."}
        </p>
        <ul style={{ margin: 0, paddingLeft: 18 }} className="muted">
          <li>300 agent messages a day</li>
          <li>All data sources, 1–5 s refresh</li>
          <li>30-day history and 20 alert rules</li>
        </ul>
        {enterprise ? (
          <a className="btn primary block" href="mailto:sales@marketmind.example?subject=Enterprise">Contact sales</a>
        ) : (
          <Link className="btn primary block" href="/subscribe">Start 7-day free trial</Link>
        )}
        <button className="btn ghost" onClick={onClose}>Keep exploring the demo</button>
      </div>
    </div>
  );
}
