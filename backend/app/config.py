"""Central configuration — environment variables (with .env fallback)."""
import os
from pathlib import Path


def _load_dotenv() -> None:
    """Load key=value pairs from project .env without overriding existing env vars."""
    root = Path(__file__).resolve().parents[2]
    for env_file in (root / ".env", root / "backend" / ".env"):
        if not env_file.is_file():
            continue
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k:
                os.environ.setdefault(k, v)


_load_dotenv()


def _b(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).lower() in ("1", "true", "yes")


def _int_set(name: str) -> set[int]:
    out: set[int] = set()
    for part in os.getenv(name, "").split(","):
        part = part.strip()
        if part.lstrip("-").isdigit():
            out.add(int(part))
    return out


class Settings:
    # --- infra -------------------------------------------------------------
    redis_url: str = os.getenv("REDIS_URL", "")            # "" => in-memory bus
    meili_url: str = os.getenv("MEILI_URL", "")            # "" => in-memory search
    meili_key: str = os.getenv("MEILI_MASTER_KEY", "")
    db_path: str = os.getenv("DB_PATH", "marketmind.db")

    # --- LLM (Cursor SDK when CURSOR_KEY is set, else vLLM OpenAI-compatible)
    cursor_api_key: str = os.getenv("CURSOR_KEY") or os.getenv("CURSOR_API_KEY", "")
    cursor_model: str = os.getenv("CURSOR_MODEL", "auto")
    vllm_base_url: str = os.getenv("VLLM_BASE_URL", "http://localhost:8000/v1")
    vllm_model: str = os.getenv("VLLM_MODEL", "Qwen/Qwen2.5-7B-Instruct-AWQ")
    vllm_api_key: str = os.getenv("VLLM_API_KEY", "EMPTY")
    llm_timeout_s: float = float(os.getenv("LLM_TIMEOUT_S", "60"))

    # --- Telegram bot ------------------------------------------------------
    telegram_bot_token: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    telegram_channel: str = os.getenv("TELEGRAM_CHANNEL", "@vincent_signal").lstrip("@").strip()
    telegram_allowed_chat_ids: set[int] = _int_set("TELEGRAM_ALLOWED_CHAT_IDS")
    telegram_tier: str = os.getenv("TELEGRAM_TIER", "pro")

    # --- auth --------------------------------------------------------------
    jwt_secret: str = os.getenv("JWT_SECRET", "dev-only-change-me")
    demo_token_ttl_s: int = int(os.getenv("DEMO_TOKEN_TTL_S", str(24 * 3600)))

    # --- providers ---------------------------------------------------------
    providers: list[str] = [p.strip() for p in os.getenv("PROVIDERS", "iboard,openmeteo").split(",") if p.strip()]
    iboard_base_url: str = os.getenv("IBOARD_BASE_URL", "https://iboard-query.ssi.com.vn")
    iboard_chart_url: str = os.getenv("IBOARD_CHART_URL", "https://iboard-api.ssi.com.vn")
    iboard_poll_s: float = float(os.getenv("IBOARD_POLL_S", "5"))
    market_retention_days: int = int(os.getenv("MARKET_RETENTION_DAYS", "30"))
    ssi_consumer_id: str = os.getenv("SSI_CONSUMER_ID", "")
    ssi_consumer_secret: str = os.getenv("SSI_CONSUMER_SECRET", "")
    ssi_base_url: str = os.getenv("SSI_BASE_URL", "https://fc-data.ssi.com.vn/api/v2/Market")

    # --- billing -----------------------------------------------------------
    # mock => accept "mock:<product>:<txid>" receipts; real => must implement verifiers
    billing_mode: str = os.getenv("BILLING_MODE", "mock")
    trial_days: int = int(os.getenv("TRIAL_DAYS", "7"))
    grace_days: int = int(os.getenv("GRACE_DAYS", "6"))

    # --- notifications -----------------------------------------------------
    fcm_server_key: str = os.getenv("FCM_SERVER_KEY", "")   # "" => log-only sender
    notify_tick_s: int = int(os.getenv("NOTIFY_TICK_S", "60"))

    cors_origins: list[str] = os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",")
    run_background: bool = _b("RUN_BACKGROUND", True)


settings = Settings()
