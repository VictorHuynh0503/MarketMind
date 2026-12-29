"""Central configuration — environment variables only, no SDK dependencies."""
import os


def _b(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).lower() in ("1", "true", "yes")


class Settings:
    # --- infra -------------------------------------------------------------
    redis_url: str = os.getenv("REDIS_URL", "")            # "" => in-memory bus
    meili_url: str = os.getenv("MEILI_URL", "")            # "" => in-memory search
    meili_key: str = os.getenv("MEILI_MASTER_KEY", "")
    db_path: str = os.getenv("DB_PATH", "marketmind.db")

    # --- LLM (vLLM OpenAI-compatible server) -------------------------------
    vllm_base_url: str = os.getenv("VLLM_BASE_URL", "http://localhost:8000/v1")
    vllm_model: str = os.getenv("VLLM_MODEL", "Qwen/Qwen2.5-7B-Instruct-AWQ")
    vllm_api_key: str = os.getenv("VLLM_API_KEY", "EMPTY")
    llm_timeout_s: float = float(os.getenv("LLM_TIMEOUT_S", "60"))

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
