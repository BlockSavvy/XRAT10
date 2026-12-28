from functools import lru_cache
from typing import List, Optional

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "testserver"}
_SECRET_FIELDS = (
    "XAI_API_KEY",
    "X_BEARER_TOKEN",
    "X_API_KEY",
    "X_API_SECRET",
    "X_ACCESS_TOKEN",
    "X_ACCESS_TOKEN_SECRET",
    "CALLBACK_URL",
    "CLIENT_SECRET",
    "SECRET_KEY",
    "ADMIN_TOKEN",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
        populate_by_name=True,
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
    CALLBACK_URL: str = Field(default="", validation_alias=AliasChoices("CALLBACK_URL", "X_CALLBACK_URL"))

    DATABASE_URL: str = "sqlite:///./analyses.db"

    SECRET_KEY: str = "dev-only-change-me"
    ADMIN_TOKEN: str = ""
    CORS_ORIGINS: str = "https://xrat10.aiya.sh,https://xrat10.vercel.app,http://127.0.0.1:8000,http://localhost:8000"

    XAI_API_KEY: str = ""
    XAI_MODEL: str = "grok-3-mini"
    XAI_BASE_URL: str = "https://api.x.ai/v1"
    XAI_TIMEOUT_SECONDS: float = 25.0

    MAX_REPLIES_PER_SCAN: int = 300
    MAX_REPLY_PAGES: int = 3
    CACHE_TTL_SECONDS: int = 3600
    BOT_RISK_THRESHOLD: float = 0.5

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

    @field_validator(*_SECRET_FIELDS, mode="before")
    @classmethod
    def _strip_secrets(cls, value):
        if isinstance(value, str):
            return value.strip()
        return value

    @property
    def x_callback_url(self) -> str:
        return (self.CALLBACK_URL or "").strip()

    @property
    def callback_url(self) -> str:
        if self.x_callback_url:
            return self.x_callback_url
        return f"{self.BASE_URL.rstrip('/')}/callback"

    @property
    def bot_user_id(self) -> str:
        return (self.BOT_USER_ID or "").strip()

    @property
    def bot_username(self) -> str:
        return (self.BOT_USERNAME or "").lstrip("@").strip()

    @property
    def x_access_token(self) -> str:
        return self.X_ACCESS_TOKEN

    @property
    def x_access_token_secret(self) -> str:
        return self.X_ACCESS_TOKEN_SECRET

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


def _first_header_value(value: Optional[str]) -> str:
    if not value:
        return ""
    return value.split(",")[0].strip()


def _hostname(host: str) -> str:
    host = (host or "").strip()
    if host.startswith("["):
        return host.split("]")[0].lstrip("[").lower()
    return host.split(":")[0].lower()


def public_callback_url(request=None, settings: Optional[Settings] = None) -> str:
    """Return the OAuth callback URL X should redirect to.

    An explicit CALLBACK_URL / X_CALLBACK_URL wins. Otherwise derive
    `{scheme}://{host}/callback` from the incoming request, honoring
    X-Forwarded-Proto / X-Forwarded-Host so Railway never sends X an
    `http://` callback for the public site.
    """
    settings = settings or get_settings()
    if settings.x_callback_url:
        return settings.x_callback_url
    if request is None:
        return settings.callback_url

    headers = getattr(request, "headers", {}) or {}
    proto = _first_header_value(headers.get("x-forwarded-proto")) or getattr(
        getattr(request, "url", None), "scheme", ""
    ) or "https"
    host = (
        _first_header_value(headers.get("x-forwarded-host"))
        or _first_header_value(headers.get("host"))
        or getattr(getattr(request, "url", None), "netloc", "")
    )
    proto = proto.lower()
    hostname = _hostname(host)
    if hostname and hostname not in _LOCAL_HOSTS and proto != "https":
        proto = "https"
    if not host:
        return settings.callback_url
    return f"{proto}://{host}/callback"
