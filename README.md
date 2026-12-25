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

### SSI iBoard
`providers/ssi.py` calls SSI **FastConnect Data** (the official API behind iBoard) with raw REST. Set `SSI_CONSUMER_ID` /
`SSI_CONSUMER_SECRET` (created in iBoard → API Service) and add `ssi` to `PROVIDERS`. Field names follow SSI's published specs
— verify against your account's responses. **Check SSI/HOSE licence terms before redistributing the data to end users**; the
Free demo deliberately uses simulated data.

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
