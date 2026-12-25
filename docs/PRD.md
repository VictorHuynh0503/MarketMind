# PRD: MarketMind — Real-Time Market Data Agent

| | |
|---|---|
| **Author** | Product Owner |
| **Status** | Draft v1.0 for engineering review |
| **Date** | 2026-12-03 |
| **Platforms** | iOS, Android (native/Capacitor wrapper), Web (Next.js) |

---

## 1. Executive Summary

**Problem.** Retail and professional investors in Vietnam juggle price boards (e.g. SSI iBoard), news, and spreadsheets. Existing boards show *data*, not *meaning*. Generic chatbots give meaning but have no live data and cannot be trusted with numbers.

**Solution.** MarketMind is a chatbot agent that sits on a **multi-source real-time data backend**. The backend ingests many APIs (stock price boards such as SSI FastConnect, weather, FX/crypto, and any future provider through a plug-in adapter), keeps the latest state in a real-time store, indexes instruments in a search engine, and lets a **self-hosted open-weight LLM served by vLLM** analyse that live data on request. Every answer is grounded in a data snapshot injected into the prompt, with the snapshot timestamp shown to the user.

**Why open-weight + vLLM.** Predictable unit cost (no per-token vendor bill), data stays in our infrastructure (Enterprise requirement), OpenAI-compatible API means the model is swappable (Qwen, Llama, Gemma, Mistral…) with a config change.

**Business model.** Three tiers (Free / Pro / Enterprise). Free is a **zero-signup demo session** that drops the user into a playground with live data. Pro is sold through **Apple / Google In-App Purchase** with a one-tap flow. Enterprise is sales-led (API keys, SLA, private data connectors).

**Success metrics (first 90 days after launch)**

| Metric | Target |
|---|---|
| Demo → first chat message | ≥ 60 % |
| Demo → Pro trial start | ≥ 6 % |
| Trial → paid conversion | ≥ 35 % |
| Involuntary churn recovered (billing retry) | ≥ 40 % |
| p95 time-to-first-token | ≤ 2.5 s |
| Data freshness shown in UI | ≤ 5 s on Pro, ≤ 60 s on Free |

**Non-goals (v1).** Order placement / brokerage, personalised investment advice, web-based card payments for digital content (see §4.2), user-authored data connectors.

> **Regulatory note.** The agent provides *market information and analysis*, not investment advice. A disclaimer is shown in the UI and appended by the system prompt. Legal review for Vietnamese securities-advisory rules is required before launch.

---

## 2. User Stories

**Personas:** *Linh* (retail investor, Free→Pro), *Minh* (active trader, Pro), *Hoa* (head of research at a brokerage, Enterprise).

### Discovery & demo
- **US-1** As a visitor, I tap **Free / Try demo** and immediately get a playground with live (or simulated) prices, so I can judge the product without registering.
- **US-2** As a demo user, I can search symbols, watch a live board, and ask the agent questions about the data on screen.
- **US-3** As a demo user, when I exceed my daily message quota I see what Pro unlocks, not a dead end.

### Tier comparison
- **US-4** As a visitor, I see Free / Pro / Enterprise side-by-side with clear limits (messages, data sources, refresh rate, history, alerts, API access).
- **US-5** As a user, locked features show a lock + the tier needed, and tapping opens the paywall.

### Onboarding & purchase
- **US-6** As a user, I subscribe to Pro with **one tap** using my Apple ID / Google account (Face ID / biometric confirm), without typing a card.
- **US-7** As a new Pro subscriber, I get a 7-day free trial once per Apple ID / Google account, and I'm told clearly when it ends and what it will cost.
- **US-8** As a user, I can **Restore Purchases** after reinstalling or switching devices.

### Lifecycle
- **US-9** As a subscriber, in **Settings → Subscription** I see plan, status, renewal/expiry date and price.
- **US-10** I can upgrade (immediate, prorated by the store) or downgrade (effective at period end) in-app.
- **US-11** I can cancel in-app (deep-link to the store's subscription page) and keep access until the period ends.
- **US-12** If my payment fails, I keep access during a grace period and am prompted to fix my payment method.

### Retention notifications
- **US-13** I'm notified before my trial ends, when it converts, when it renews, when payment fails, and when I'm about to lose access.

### Data & agent
- **US-14** As a user, I ask "Which VN30 stocks are moving most today and why might that be?" and get an answer using current numbers with a visible "as of" time.
- **US-15** As a Pro user, I can combine sources (e.g. weather + agri/energy stocks) in one question.
- **US-16** As Enterprise, I get an API key and can attach private data sources.

---

## 3. Functional Requirements

### 3.1 Data backend (multi-API flow)

| ID | Requirement | Priority |
|---|---|---|
| FR-1 | **Provider adapter interface**: `name`, `poll_interval`, `fetch() -> list[Tick]`; adding an API = adding one file and registering it. | P0 |
| FR-2 | Ship adapters: **SSI FastConnect** (stocks, requires customer-issued key), **Simulated VN market** (default; used for demo and offline dev), **Open-Meteo weather** (keyless). | P0 |
| FR-3 | Normalise all provider data into a common `Tick {source, symbol, kind, price, change, change_pct, volume, ts, extra}`. | P0 |
| FR-4 | Publish every tick to a **real-time store** (Redis Streams for history/replay + hash for latest state). Falls back to in-memory when Redis is absent. | P0 |
| FR-5 | **Search database** (Meilisearch) indexes instruments (symbol, name, exchange, sector, source) with typo tolerance and VN diacritic-insensitive matching. In-memory fallback. | P0 |
| FR-6 | **Streaming endpoint** (SSE) pushes tick updates to the frontend; rate-limited by tier (Free: ≥ 5 s batches, Pro: 1 s, Enterprise: raw). | P0 |
| FR-7 | Provider failures are isolated: a failing provider is marked `degraded`, retried with backoff, and surfaced in `/api/health` and in the UI freshness badge. | P0 |
| FR-8 | Source registry endpoint lists sources, status, last update. | P1 |

### 3.2 LLM agent

| ID | Requirement | Priority |
|---|---|---|
| FR-9 | Chat via an **OpenAI-compatible vLLM endpoint** (`/v1/chat/completions`, streaming). Model name and base URL configurable. | P0 |
| FR-10 | **Grounding**: before each call, the backend selects relevant data (symbols mentioned, top movers, requested sources) and injects a *data snapshot with timestamp* into the prompt. The model is instructed to use only that data for numbers. | P0 |
| FR-11 | System prompt is a **Markdown template** file (`prompts/system.md`) rendered with tier, language, snapshot. | P0 |
| FR-12 | Language follows the user's message (Vietnamese / English). | P1 |
| FR-13 | Graceful degradation: if vLLM is unreachable, the API returns a deterministic rule-based market summary and flags `degraded_llm=true`. | P1 |
| FR-14 | Every answer carries a disclaimer and the snapshot time. | P0 |

### 3.3 Tiers (UI + enforcement)

| Capability | **Free** (demo) | **Pro** | **Enterprise** |
|---|---|---|---|
| Price | 0 | ~$9.99 / month or ~$79.99 / year (store-priced) | Contact sales |
| Trial | – | 7 days, once per account | Pilot by contract |
| Agent messages / day | 10 | 300 | Unlimited (fair use) |
| Data sources | Stocks (simulated/delayed) | All public sources | All + private connectors |
| Data refresh | 5 s batches (simulated / delayed) | 1–5 s | Real-time (raw stream) |
| History window | 1 day | 30 days | 1 year+ |
| Symbols on board | 10 | 100 | Unlimited |
| Alerts | – | 20 rules | Unlimited + webhooks |
| Multi-source questions | – | ✔ | ✔ |
| API key / programmatic access | – | – | ✔ |
| Data stays in customer VPC / SSO / SLA | – | – | ✔ |
| Support | Community | Email | Dedicated |

- **FR-15** Entitlements are defined **once** in the backend (`tiers.py`) and served to the client at `GET /api/tiers`; the UI renders from that payload, so UI and enforcement cannot drift.
- **FR-16** The pricing screen highlights the user's current tier, marks Pro as "Most popular", shows store-localised price strings (from StoreKit / Play Billing), and shows trial terms next to the CTA.
- **FR-17** Server enforces quotas (messages/day, symbols, source access, refresh rate) and returns `402`-style `upgrade_required` payloads that the UI turns into the paywall.

### 3.4 Demo session (Free)

- **FR-18** Tapping **Free / Try demo** calls `POST /api/demo/session`, which creates an anonymous user (tier `free`, 24 h token) — **no email, no password, no payment**.
- **FR-19** Opens **/demo**: live board, symbol search, mini-chart sparkline per row, chat panel with suggested prompts, source/freshness badges, locked-feature chips (Pro/Enterprise) that open the paywall.
- **FR-20** Demo data defaults to the simulated provider so it works 24/7 including outside trading hours; a badge reads *"Simulated / delayed data"* where applicable.
- **FR-21** Quota banner (`7 / 10 messages left today`). Hitting the limit shows the paywall with context.

### 3.5 One-Tap Subscribe (Apple / Google IAP)

Flow (client = native shell; web build shows a simulated sheet for dev):

1. User taps **Start 7-day free trial** on the Pro card.
2. App calls store SDK (StoreKit 2 `Product.purchase()` / Play Billing `launchBillingFlow`) → **system sheet** (Face ID / fingerprint). No in-app form, no card entry.
3. App receives the transaction (`signedTransaction` JWS on iOS, `purchaseToken` on Android) and calls `POST /api/billing/verify`.
4. Backend **verifies server-side** with Apple App Store Server API / Google Play Developer API, writes the subscription, and returns the new entitlements.
5. App finishes the transaction (`finish()` / `acknowledgePurchase` within **3 days** or Google auto-refunds).
6. UI flips to Pro instantly; confetti + "Trial ends on <date>" confirmation.
7. Source of truth afterwards = **store server notifications** (Apple ASSN v2, Google RTDN) → `POST /api/billing/apple/notify`, `/google/notify`.

Requirements:
- **FR-22** Friction budget: ≤ 2 taps and 0 text fields from paywall to active subscription.
- **FR-23** Idempotent verification (same transaction id twice = same result).
- **FR-24** `appAccountToken` (Apple) / `obfuscatedAccountId` (Google) = our user id, so notifications map back to users.
- **FR-25** **Restore Purchases** button on paywall and in Settings (App Store guideline 3.1.1).
- **FR-26** Paywall shows price, billing period, trial length, auto-renew and cancel terms, links to ToS and Privacy (guideline 3.1.2).

### 3.6 Subscription lifecycle (Settings → Subscription)

| Action | Behaviour | Platform-compliant implementation |
|---|---|---|
| **View** | Plan, status (trial / active / grace / billing-retry / expired / cancelled), next billing or expiry date, price, store | Read from our DB, kept current by store notifications |
| **Upgrade** (Pro monthly → Pro yearly, Pro → Enterprise) | Immediate; store prorates | Apple: purchase in same subscription group (upgrade/crossgrade). Google: `setSubscriptionUpdateParams` with `IMMEDIATE_AND_CHARGE_PRORATED_PRICE`. Enterprise = contact-sales (not IAP). |
| **Downgrade** (yearly → monthly) | Takes effect at period end; UI states the date | Apple: downgrade in same group is deferred. Google: `DEFERRED` replacement mode. |
| **Cancel** | Access continues until period end; no data deleted | Deep-link to `https://apps.apple.com/account/subscriptions` / `https://play.google.com/store/account/subscriptions?sku=…&package=…`. The app **cannot** cancel on the store's behalf; it shows the result after the store notification arrives. |
| **Resubscribe** | One tap from Settings while status = cancelled/expired | New purchase; no second free trial |
| **Billing problem** | Banner "Update payment method" with deep-link | Store-managed; we respect grace period |

- **FR-27** All lifecycle state transitions are driven by a single state machine (§5.4) so UI, entitlement, and notifications stay consistent.
- **FR-28** Entitlement check = `status ∈ {trial, active, grace}` **and** `now < expires_at`.

### 3.7 Retention triggers (push notifications)

| Trigger | Timing | Message (EN) | CTA |
|---|---|---|---|
| Welcome / trial started | Immediate | "Your 7-day Pro trial is live. Try asking: *Which VN30 stocks moved most today?*" | Open demo prompt |
| Trial value reminder | Day 3 | "You've asked {n} questions & watched {m} symbols. Pro keeps going after day 7." | Open app |
| **Trial expiring** | T-48 h and T-24 h | "Your trial ends tomorrow. You'll be charged {price} on {date}. Manage anytime in Settings." | Manage subscription |
| **Renewal success** | On `DID_RENEW` / `SUBSCRIPTION_RENEWED` | "Pro renewed — thanks! Next renewal {date}." | View receipt |
| Upcoming renewal (annual only) | T-7 d | "Your yearly plan renews on {date} for {price}." | Manage |
| **Payment failed** | Immediately, then day 3, day 6 of grace | "We couldn't process your payment. Update your payment method to keep Pro." | Deep-link to store payment page |
| Access lost | On expiry | "Pro has ended. Your watchlists are saved — resubscribe any time." | Resubscribe |
| Win-back | Day 14 / 30 after expiry | "Markets moved while you were away: {top mover}. Come back to Pro." | Paywall |
| Quota nudge (Free) | At 80 % of daily messages | "2 messages left today. Pro gives you 300." | Paywall |

Rules: max 1 marketing push/day, quiet hours 22:00–07:00 local (transactional billing messages exempt), per-category opt-out in Settings, no promotional pushes without opt-in where required (e.g. EU/ePrivacy). Apple prohibits using push for *advertising* without explicit opt-in (guideline 4.5.4) — win-back and quota nudges are therefore **opt-in**.

### 3.8 Platform compliance checklist

- Digital content / features unlocked in the app **must** use IAP on iOS (3.1.1) and Google Play Billing on Android. No external purchase links except where the store/region permits (US storefront link-out entitlement, EU DMA alternative terms) — separately gated feature flag, off by default.
- Subscription terms shown before purchase; cancel instructions visible.
- Account deletion in-app (5.1.1(v)), and deleting the account does **not** cancel the store subscription — the UI says so and links to the store.
- Enterprise contracts sold outside the app are allowed ("business-to-business"); the app can sign in to an existing Enterprise account but must not advertise outside-purchase for Pro.

---

## 4. Technical Constraints

### 4.1 Architecture

```
 Provider APIs ──► Adapters ──► Normaliser ──► Redis (Streams + latest hash) ──► SSE /api/stream
 (SSI, Weather,     (async      (Tick)              │                              │
  simulated…)        pollers)                       ├──► Meilisearch (instruments) ─► /api/search
                                                    └──► Snapshot builder ──► Prompt (system.md) ──► vLLM ──► SSE /api/chat
 Apple / Google ──► /api/billing/* ──► Subscription state machine ──► Entitlements ──► tier guards
                                                    └──► Notification scheduler ──► FCM / APNs
```

### 4.2 Platform fees & pricing economics

| Item | Fact / assumption (verify at launch) | Impact |
|---|---|---|
| Apple commission | 30 % standard; **15 %** via App Store Small Business Program (< $1M proceeds/yr) and for subscriptions after a subscriber's **first year** | Plan list price with ~70 % net in year 1 |
| Google commission | **15 %** on subscriptions from day 1 | Net 85 % |
| Web payments (Stripe etc.) | Cheaper (~3 %), but **not allowed** to unlock digital features inside the iOS/Android app except where store rules/regional law permit | Keep as feature-flagged, off by default |
| Enterprise | Invoiced outside the stores | No platform fee |
| Tax | Stores act as merchant of record in most markets (VAT handled), pay out net | Finance reconciles from store reports |
| FX / VN pricing | Use store **price tiers per storefront**; do not hard-code USD | Pro VND price set per Apple/Google price matrix |

Unit economics guardrail: GPU cost per Pro user per month must stay **< 25 % of net revenue** (≈ $1.75 of $7 net). Levers: 300 msg/day cap, context-size cap (snapshot ≤ 3 k tokens), prefix caching in vLLM, smaller model for Free.

### 4.3 PCI-DSS & payment-data scope

- **Card data never touches our systems.** Apple/Google collect payment; we receive only transaction ids, product ids, status, dates. This keeps MarketMind at **PCI DSS SAQ A–equivalent / out of cardholder-data scope**.
- **Never** log, store, or request PAN, CVV, expiry, or billing address. Add a CI grep/secret-scan rule and a log scrubber for 13–19 digit sequences.
- Enterprise invoicing by a third-party processor (hosted payment page / invoice) — redirect only, no card fields in our UI. If a web checkout is ever added, use hosted fields (Stripe Elements/Checkout) to remain SAQ A.
- Server-to-store credentials (App Store Connect API key `.p8`, Google service account JSON) live in a secrets manager, never in the repo or client; rotated every 90 days.
- TLS 1.2+ everywhere; webhook endpoints validate signatures (Apple JWS chain → Apple Root CA G3; Google Pub/Sub OIDC token) and are IP/rate limited.
- Personal data (account id, device push token, chat history): GDPR/PDPD (Vietnam Decree 13/2023) — consent, export, delete; chat logs retention 30 days default, Enterprise configurable.

### 4.4 Security & abuse

- JWT (HS256 for demo; RS256 + rotation in production) with `tier`, `sub`; demo sessions are anonymous and rate-limited by IP + device id.
- Prompt-injection hygiene: provider data is passed as quoted JSON in a delimited block; the model has no tool that can mutate state.
- LLM output is never executed; no PII in prompts beyond the question.
- Per-tier rate limits at the API gateway and in-app quotas in the DB.

### 4.5 LLM serving (vLLM)

| Constraint | Detail |
|---|---|
| Model | Any open-weight chat model with good Vietnamese: e.g. Qwen2.5/3 Instruct family, Llama 3.x Instruct, Gemma. Licence must allow commercial use — **legal check per model**. |
| Serving | `vllm serve <model> --max-model-len 8192 --enable-prefix-caching`; OpenAI-compatible API on :8000 |
| Sizing | Dev/VPS (2 vCPU / 8 GB, no GPU): tiny model or remote endpoint only. Production: ≥ 1× 24 GB GPU for 7–8B (AWQ/FP8) ; scale with replicas behind a load balancer |
| Latency | p95 TTFT ≤ 2.5 s; streaming tokens to client |
| Context budget | System ≤ 600 tokens + snapshot ≤ 3 000 + history ≤ 2 000 |
| Fallback | Rule-based summary when vLLM down (FR-13) |

### 4.6 Data-source constraints (important)

- **SSI iBoard / FastConnect.** Market data via SSI FastConnect requires a customer-issued **consumer ID/secret** (registered on iBoard) and follows SSI's terms. Endpoints used: `POST …/api/v2/Market/AccessToken`, `GET …/Market/IntradayOhlc`, `…/Market/Securities`, plus the streaming hub for ticks. **Redistribution of exchange data to third-party end users is typically licensed separately** — confirm licensing with SSI/HOSE before shipping live data to Free or Pro users. This is why the Free demo defaults to simulated/delayed data.
- Scraping the iBoard website is **out of scope** (ToS, fragility); only official APIs.
- Providers have rate limits; each adapter declares `poll_interval` and is back-off protected.
- Market hours: HOSE 09:00–11:30, 13:00–14:45 ICT (verify); UI shows "market closed" and last close.

### 4.7 Non-functional

| Area | Requirement |
|---|---|
| Availability | 99.5 % API (Pro), 99.9 % Enterprise SLA |
| Freshness | Tick-to-client ≤ 2 s (Pro) |
| Scalability | 5 k concurrent SSE connections / backend instance |
| Observability | Structured logs, `/api/health`, per-provider lag metric, LLM TTFT/tokens metric, billing-webhook failure alert |
| Data retention | Ticks 24 h in Redis stream (capped), history in a TSDB (Phase 2: TimescaleDB/ClickHouse) |
| Accessibility | WCAG 2.1 AA, dynamic type, colour-blind-safe up/down indicators (arrows, not only colour) |
| Localisation | vi-VN, en-US at launch |

### 4.8 Assumptions, risks, open questions

| # | Risk / question | Mitigation / owner |
|---|---|---|
| R1 | Exchange-data redistribution licence | Legal + SSI partnership; ship simulated/delayed first |
| R2 | LLM hallucinating numbers | Snapshot grounding, "as of" stamp, numbers validator (Phase 2) |
| R3 | Financial-advice regulation | Disclaimer, no buy/sell imperatives in system prompt, legal sign-off |
| R4 | GPU cost > budget | Quotas, prefix caching, quantised model, smaller Free model |
| R5 | Apple review rejection (3.1.x) | Follow §3.8; pre-submission checklist |
| Q1 | Final price points per storefront | Product + Finance |
| Q2 | Is Enterprise self-serve at all? | Sales / Product |

### 4.9 Release plan

- **Phase 0 (this repo):** simulated + SSI + weather adapters, Redis, Meilisearch, vLLM chat, demo playground, tiers, billing state machine with mock verification, notification scheduler (log sender).
- **Phase 1:** real StoreKit 2 / Play Billing in a Capacitor shell, real server verification, FCM/APNs sender, alerts engine + webhooks.
- **Phase 2:** history store, numbers validator, Enterprise connectors & SSO, evaluation harness for answer quality.
