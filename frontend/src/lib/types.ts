export interface Tick {
  source: string;
  symbol: string;
  kind: string;
  price: number;
  change: number;
  change_pct: number;
  volume: number;
  ts: number;
  extra: Record<string, unknown>;
}

export interface Tier {
  id: "free" | "pro" | "enterprise";
  label: string;
  tagline: string;
  price_monthly_usd: number | null;
  price_yearly_usd: number | null;
  trial_days: number;
  messages_per_day: number;
  max_symbols: number;
  min_stream_interval_s: number;
  support: string;
  cta: string;
  popular: boolean;
}

export interface TiersPayload {
  tiers: Tier[];
  matrix: { label: string; values: Record<string, string> }[];
  products: Record<string, { tier: string; period_days: number; price: string }>;
  trial_days: number;
}

export interface Subscription {
  tier: string;
  status: "none" | "trial" | "active" | "grace" | "cancelled" | "expired";
  product_id?: string;
  store?: string;
  price_label?: string;
  auto_renew?: boolean;
  expires_at?: number;
  trial_end?: number | null;
  grace_until?: number | null;
  pending_product?: string | null;
  can_start_trial: boolean;
  actions: string[];
  manage_url?: string;
}

export interface Me {
  user_id: string;
  tier: "free" | "pro" | "enterprise";
  limits: Tier;
  quota: { used: number; limit: number; remaining: number | null };
  subscription: Subscription;
}

export interface Hit {
  id: string;
  symbol: string;
  name: string;
  exchange: string;
  sector: string;
  source: string;
  kind: string;
}

export interface PushItem {
  id: number;
  kind: string;
  title: string;
  body: string;
  deeplink: string;
  send_at: number;
  sent_at: number | null;
}

export interface TickerHistory {
  symbol: string;
  name: string;
  unit: string;
  resolution: "1D" | "15m";
  limited_by_plan: boolean;
  content: string;
  summary: { close: number; high: number; low: number; change_pct: number; total_volume: number };
  candles: { time: string; open: number; high: number; low: number; close: number; volume: number }[];
}

export interface UpgradeInfo {
  feature: string;
  required_tier: string;
  detail: string;
}
