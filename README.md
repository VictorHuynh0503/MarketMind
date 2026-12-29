# MarketMind — real-time market-data agent (open-weight LLM on vLLM)

Product spec: [`docs/PRD.md`](docs/PRD.md). This repo is the working Phase-0 implementation.

```
 providers (simulated | SSI FastConnect | Open-Meteo | your own)
      │  async pollers, isolated failures, back-off
      ▼
 Redis Streams + latest-hash ──► SSE /api/stream   (tier-throttled)     ──► Next.js live board
      │                         
      ├──► Meilisearch (instrument search, diacritic-insensitive)       ──► symbol search
      └──► snapshot builder ─► prompts/system.md ─► vLLM (OpenAI API)   ──► SSE /api/chat (grounded answers)
 Apple/Google IAP ─► /api/billing/* ─► subscription state machine ─► entitlements ─► tier guards
                                              └─► notification scheduler (trial / renewal / payment-failed …)
```

## Quick start (no GPU, no Docker) — about 2 minutes

```bash
# 1. backend (in-memory bus + search; falls back to a rule-based answer if no LLM)
cd backend && pip install -r requirements.txt
python scripts/mock_vllm.py &                      # optional: OpenAI-compatible stub on :8000
uvicorn app.main:app --port 8080

# 2. frontend
cd ../frontend && npm install && npm run dev       # http://localhost:3000
```
Click **Try the live demo** on the landing page → playground. **Start 7-day free trial** → simulated store sheet →
**Settings** shows lifecycle controls, push inbox and a dev panel that simulates Apple/Google server events and time travel.

## Full stack (Redis + Meilisearch + vLLM)

```bash
cp .env.example .env              # set JWT_SECRET, MEILI_MASTER_KEY, VLLM_MODEL …
docker compose up --build         # redis, meilisearch, backend :8080, frontend :3000
docker compose --profile gpu up   # + vLLM server on :8000 (needs NVIDIA GPU)
```
No GPU? Point `VLLM_BASE_URL` at any OpenAI-compatible endpoint. If the LLM is unreachable the API still answers with a
deterministic summary and flags it in the UI, so the demo never dead-ends.

## Adding a data API (the "many APIs" flow)

1. Create `backend/app/providers/myapi.py` — subclass `Provider`, implement `instruments()` and `fetch() -> list[Tick]`.
2. Register it in `providers/__init__.py` and add its name to `PROVIDERS=` in `.env`.
That's it: it's polled, streamed to the UI, indexed for search, and available to the agent. Tier source rules live in `tiers.py`.

### SSI iBoard (default, real VN30 data)
All SSI code is in `providers/ssi/`; URLs are in `endpoints.py`. It polls VN30/VN100 stocks, the VNINDEX/VN30/VN100 indices
and index futures every `IBOARD_POLL_S` seconds (no key). SQLite (`DB_PATH`) keeps `market_ticks` (one row per symbol and
minute) and `index_points` for `MARKET_RETENTION_DAYS` days, and daily `candles` for every ticker you ask about.

Clicking a ticker opens `/ticker/{symbol}`: spread to its index, volume per interval, buying/selling per price and unusual
activity (`GET /api/analysis/{symbol}?days=1&bucket=5`, thresholds at the top of `providers/ssi/analysis.py`). Buying/selling comes
from SSI's trade list, which covers the current session only and is rate-limited, so a busy contract takes a few minutes to load.
Loaded trades are kept in `market_trades`.

`GET /api/history/{symbol}?days=30` returns price, volume and a text `content` summary as JSON. The chatbot uses the same data
for questions such as "FPT history last 30 days". The plan's `history_days` applies (Free: latest session in 15-minute bars).
The endpoints are undocumented and may change. Set `PROVIDERS=simulated,openmeteo` for fake quotes that move 24/7.

### SSI FastConnect
`providers/ssi/fastconnect.py` calls SSI **FastConnect Data** (the official API behind iBoard) with raw REST. Set `SSI_CONSUMER_ID` /
`SSI_CONSUMER_SECRET` (created in iBoard → API Service) and add `ssi` to `PROVIDERS`. Field names follow SSI's published specs
— verify against your account's responses. **Check SSI/HOSE licence terms before redistributing the data to end users**.
This applies to the default `iboard` provider too: use `simulated` for a public demo until that is cleared.

## What is real vs. stubbed (read before shipping)

| Area | Status |
|---|---|
| Providers, bus, search, SSE, tier enforcement, quotas, chat grounding, vLLM streaming | Implemented and tested |
| Subscription state machine, entitlements, idempotent purchase, upgrade/downgrade/cancel, trial-once | Implemented and tested |
| Notification templates (EN/VI), dedupe, quiet hours, marketing opt-in, scheduler | Implemented and tested; sender is log-only unless FCM is configured |
| **Apple / Google receipt verification** | **Mock only** (`BILLING_MODE=mock`). Real mode returns 501 until you implement App Store Server API / Play Developer API calls and Apple JWS chain verification in `billing/service.py` |
| StoreKit 2 / Play Billing client | Web build simulates the store sheet; wrap with Capacitor/React Native and swap `StoreSheet` for the native call |
| Auth | Anonymous demo JWT (HS256). Add real accounts + RS256 before production |
| Storage | SQLite for users/subscriptions. Use Postgres in production |

## Tests
```bash
cd backend && pytest -q          # 18 tests: tiers, gating, search, chat fallback, billing state machine, notifications
cd frontend && npm run typecheck && npm run build
```
