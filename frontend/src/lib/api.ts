import type { TickerHistory, UpgradeInfo } from "./types";

export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8080";
const KEY = "mm_token";

export function getToken(): string | null {
  try {
    return localStorage.getItem(KEY);
  } catch {
    return null;
  }
}
export function setToken(t: string | null) {
  try {
    if (t) localStorage.setItem(KEY, t);
    else localStorage.removeItem(KEY);
  } catch {
    /* storage unavailable: session lives in memory only */
  }
}

export class ApiError extends Error {
  constructor(public status: number, public body: any) {
    super(typeof body === "string" ? body : JSON.stringify(body));
  }
  get upgrade(): UpgradeInfo | null {
    const d = this.body?.detail;
    return this.status === 402 && d?.error === "upgrade_required" ? (d as UpgradeInfo) : null;
  }
}

export async function api<T>(path: string, opts: { method?: string; body?: unknown; token?: string | null } = {}): Promise<T> {
  const token = opts.token === undefined ? getToken() : opts.token;
  const res = await fetch(`${API}${path}`, {
    method: opts.method ?? (opts.body ? "POST" : "GET"),
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const text = await res.text();
  let data: any = text;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    /* keep text */
  }
  if (!res.ok) throw new ApiError(res.status, data);
  return data as T;
}

export async function startDemo(): Promise<string> {
  const r = await api<{ token: string }>("/api/demo/session", { method: "POST", body: {}, token: null });
  setToken(r.token);
  return r.token;
}

export interface ChatHandlers {
  onMeta?: (m: { as_of: number; remaining: number | null; snapshot: string }) => void;
  onHistory?: (h: TickerHistory) => void;
  onToken: (t: string) => void;
  onDone?: (d: { degraded_llm: boolean }) => void;
}

/** POST + SSE over fetch (EventSource cannot POST). */
export async function chatStream(message: string, history: { role: string; content: string }[], h: ChatHandlers) {
  const token = getToken();
  const res = await fetch(`${API}/api/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
    body: JSON.stringify({ message, history }),
  });
  if (!res.ok) throw new ApiError(res.status, await res.json().catch(() => ({})));
  const reader = res.body!.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i: number;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, i);
      buf = buf.slice(i + 2);
      const ev = /^event: (.+)$/m.exec(block)?.[1];
      const data = /^data: (.+)$/m.exec(block)?.[1];
      if (!ev || data === undefined) continue;
      const j = JSON.parse(data);
      if (ev === "meta") h.onMeta?.(j);
      else if (ev === "history") h.onHistory?.(j);
      else if (ev === "token") h.onToken(j);
      else if (ev === "done") h.onDone?.(j);
    }
  }
}
