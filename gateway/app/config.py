from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEV_JWT_SECRET = "change_me_dev_only_jwt_secret_at_least_32_bytes"
_DEV_INTEGRITY_SECRET = "change_me_dev_only_super_secret"


class Settings(BaseSettings):
    """Application configuration, read from environment / .env (pydantic-settings)."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Postgres (OLTP system of record)
    database_url: str = "postgresql+psycopg://cogniguard:cogniguard_dev_pw@postgres:5432/cogniguard"

    # Redis (online feature store)
    redis_url: str = "redis://redis:6379/0"

    # Kafka (event log)
    kafka_bootstrap: str = "kafka:9092"

    # S3 / MinIO (data lake + model store)
    s3_endpoint: str = "http://minio:9000"
    s3_bucket: str = "cogniguard"
    aws_access_key_id: str = "minioadmin"
    aws_secret_access_key: str = "minioadmin"

    # Auth / integrity
    jwt_secret: str = _DEV_JWT_SECRET
    # Derives the per-nonce telemetry signing keys. Separate from jwt_secret so that
    # neither one can be used in place of the other; never leaves the server.
    integrity_secret: str = _DEV_INTEGRITY_SECRET
    jwt_alg: str = "HS256"
    jwt_ttl_minutes: int = 30
    admin_jwt_ttl_minutes: int = 480
    nonce_ttl_s: int = 120
    integrity_skew_s: int = 30

    # SMTP (real OTP delivery) — leave smtp_host empty to suppress email in dev
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from_email: str = "no-reply@cognibank.example"

    # ML
    model_dir: str = "/models"

    # LLM investigation assistant — set LLM_PROVIDER=claude + ANTHROPIC_API_KEY to enable
    llm_provider: str = "stub"
    anthropic_api_key: str = ""

    # Groq (SHAP AI explanation) — set GROQ_API_KEY to enable; omit for graceful fallback
    groq_api_key: str = ""
    groq_model: str = "llama-3.1-8b-instant"

    # Timezone the bank operates in; drives the "odd hour" feature and amplifier.
    bank_timezone: str = "Asia/Kolkata"

    # App
    app_env: str = "dev"  # dev | test | anything else is treated as a real deployment
    # Fixed one-time code for local demos without SMTP. Ignored unless app_env == "dev".
    dev_otp: str = ""
    cors_origins: str = "http://localhost:5173,http://localhost:5174"
    log_level: str = "INFO"
    run_migrations_on_start: bool = True
    run_seed_on_start: bool = True
    login_latency_budget_ms: int = 300
    payment_latency_budget_ms: int = 500

    @property
    def is_local(self) -> bool:
        return self.app_env in ("dev", "test")

    @model_validator(mode="after")
    def _refuse_default_secrets_outside_dev(self) -> "Settings":
        if not self.is_local:
            weak = [
                name
                for name, default in (
                    ("JWT_SECRET", _DEV_JWT_SECRET),
                    ("INTEGRITY_SECRET", _DEV_INTEGRITY_SECRET),
                )
                if getattr(self, name.lower()) == default or len(getattr(self, name.lower())) < 32
            ]
            if weak:
                raise ValueError(
                    f"{', '.join(weak)} must be set to a random value of 32+ characters "
                    f"when APP_ENV={self.app_env!r}"
                )
        return self


settings = Settings()
