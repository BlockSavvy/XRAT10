from functools import lru_cache
from typing import List, Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    APP_NAME: str = "AskXRatio"
    APP_HANDLE: str = "AskXRatio"
    APP_PUBLIC_URL: str = "https://xrat10.aiya.sh"
    DEBUG: bool = False
    PORT: int = 8000
    HOST: str = "0.0.0.0"

    # X API v2 (optional so demo mode works without keys)
    X_API_KEY: str = ""
    X_API_SECRET: str = ""
    X_ACCESS_TOKEN: str = ""
    X_ACCESS_TOKEN_SECRET: str = ""
    X_BEARER_TOKEN: str = ""
    BOT_USER_ID: str = "1154798569012060160"
    BOT_USERNAME: str = "AskXRatio"

    CLIENT_ID: str = ""
    CLIENT_SECRET: str = ""

    BASE_URL: str = "http://127.0.0.1:8000"
    CALLBACK_URL: str = ""

    DATABASE_URL: str = "sqlite:///./analyses.db"

    SECRET_KEY: str = "dev-only-change-me"
    ADMIN_TOKEN: str = ""
    CORS_ORIGINS: str = "https://xrat10.aiya.sh,https://xrat10.vercel.app,http://127.0.0.1:8000,http://localhost:8000"

    XAI_API_KEY: str = ""
    XAI_MODEL: str = "grok-3-mini"
    XAI_BASE_URL: str = "https://api.x.ai/v1"
    XAI_TIMEOUT_SECONDS: float = 25.0

    MAX_REPLIES_PER_SCAN: int = 100
    CACHE_TTL_SECONDS: int = 3600
    BOT_RISK_THRESHOLD: float = 0.6

    BOT_DRY_RUN: bool = True
    MENTION_POLL_SECONDS: int = 60
    DAILY_SCAN_CAP: int = 40
    DAILY_X_READ_CAP: int = 4000
    USER_COOLDOWN_SECONDS: int = 900
    THREAD_COOLDOWN_SECONDS: int = 1800
    ANALYZE_RATE_LIMIT_PER_HOUR: int = 20

    @field_validator("DEBUG", "BOT_DRY_RUN", mode="before")
    @classmethod
    def _parse_bool(cls, value):
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return value

    @property
    def callback_url(self) -> str:
        if self.CALLBACK_URL:
            return self.CALLBACK_URL
        return f"{self.BASE_URL.rstrip('/')}/callback"

    @property
    def cors_origin_list(self) -> List[str]:
        return [item.strip() for item in self.CORS_ORIGINS.split(",") if item.strip()]

    @property
    def x_read_configured(self) -> bool:
        return bool(self.X_BEARER_TOKEN)

    @property
    def x_write_configured(self) -> bool:
        return bool(
            self.X_API_KEY
            and self.X_API_SECRET
            and self.X_ACCESS_TOKEN
            and self.X_ACCESS_TOKEN_SECRET
        )

    @property
    def oauth_login_configured(self) -> bool:
        return bool(self.X_API_KEY and self.X_API_SECRET)

    @property
    def xai_configured(self) -> bool:
        return bool(self.XAI_API_KEY)

    def sqlalchemy_url(self) -> str:
        import os

        url = self.DATABASE_URL.strip() or "sqlite:///./analyses.db"
        if os.environ.get("VERCEL") and url.startswith("sqlite") and "/tmp/" not in url:
            url = "sqlite:////tmp/analyses.db"
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://") :]
        if url.startswith("postgresql://") and "+psycopg" not in url:
            url = url.replace("postgresql://", "postgresql+psycopg://", 1)
        return url


@lru_cache()
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
