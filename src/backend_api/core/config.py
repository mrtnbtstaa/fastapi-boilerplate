import json
from functools import lru_cache
from pathlib import Path

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[3]
ENV_FILE = BASE_DIR / ".env"

_WEAK_SECRETS = {"change-me", "change-me-super-secret-key", "secret", "changeme"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # ---------- app ----------
    APP_NAME: str = "FixFlow API"
    APP_VERSION: str = "0.1.0"
    APP_ENV: str = "development"
    DEBUG: bool = False
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    LOG_LEVEL: str = "INFO"
    DOCS_ENABLED: bool = True

    SECRET_KEY: str = "change-me"
    API_V1_PREFIX: str = "/api/v1"

    # ---------- database ----------
    DATABASE_URL: str
    DATABASE_ECHO: bool | None = None
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20

    # ---------- redis ----------
    REDIS_URL: str = "redis://localhost:6379/0"

    # ---------- auth ----------
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    JWT_ALGORITHM: str = "HS256"
    JWT_ISSUER: str = "fixflow"
    JWT_AUDIENCE: str = "fixflow-api"
    BCRYPT_ROUNDS: int = 12

    # ---------- otp ----------
    OTP_EXPIRE_MINUTES: int = 5
    OTP_LENGTH: int = 6
    OTP_MAX_ATTEMPTS: int = 5

    # ---------- email ----------
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = "noreply@example.com"
    SMTP_START_TLS: bool = True

    # ---------- cors ----------
    CORS_ORIGINS: list[str] = ["http://localhost:3000"]

    # ---------- trusted hosts ----------
    TRUSTED_HOSTS: list[str] = ["localhost", "127.0.0.1", "testserver"]

    # ---------- middleware ----------
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_LIMIT: int = 100
    RATE_LIMIT_WINDOW: int = 60

    # ---------- auth rate limiting ----------
    AUTH_RATE_LIMIT_ENABLED: bool = True
    AUTH_RATE_LIMIT_LIMIT: int = 10
    AUTH_RATE_LIMIT_WINDOW: int = 300  # 5 minutes
    AUTH_RATE_LIMIT_LOCKOUT_WINDOW: int = 900  # 15 minutes

    # ---------- request limits ----------
    MAX_REQUEST_BODY_SIZE: int = 1048576  # 1 MB

    IDEMPOTENCY_ENABLED: bool = True
    IDEMPOTENCY_TTL_HOURS: int = 24

    @field_validator("CORS_ORIGINS", "TRUSTED_HOSTS", mode="before")
    @classmethod
    def parse_list(cls, value):
        """Accept JSON (`["https://a"]`), comma-separated, or plain strings."""
        if isinstance(value, str):
            value = value.strip()
            if not value:
                return []
            if value.startswith("["):
                return json.loads(value)
            return [item.strip() for item in value.split(",") if item.strip()]
        return value

    @field_validator("JWT_ALGORITHM")
    @classmethod
    def validate_algorithm(cls, value: str) -> str:
        allowed = {"HS256", "HS384", "HS512"}
        if value not in allowed:
            raise ValueError(f"JWT_ALGORITHM must be one of {sorted(allowed)}")
        return value

    @model_validator(mode="after")
    def validate_production_secrets(self) -> "Settings":
        if not self.DEBUG:
            if self.SECRET_KEY in _WEAK_SECRETS or len(self.SECRET_KEY) < 32:
                raise ValueError(
                    "SECRET_KEY must be a strong value (>=32 chars) when DEBUG is false"
                )
            if "*" in self.CORS_ORIGINS:
                raise ValueError("Wildcard CORS origin is not allowed when DEBUG is false")
            if "*" in self.TRUSTED_HOSTS:
                raise ValueError("Wildcard trusted host is not allowed when DEBUG is false")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
