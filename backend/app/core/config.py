"""Application settings, loaded from environment variables only."""
from functools import lru_cache

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite+aiosqlite:///./aimo.db"
    auto_create_tables: bool = True  # dev convenience; production uses `alembic upgrade head`
    data_dir: str = "./data"

    gemini_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    groq_api_key: SecretStr | None = None
    ollama_base_url: str = "http://localhost:11434"

    # Accounts and key storage
    app_encryption_key: SecretStr | None = None  # Fernet key. If unset, one is generated in data_dir.
    allow_registration: bool = True
    cookie_secure: bool = False  # set true behind HTTPS
    cookie_samesite: str = "lax"  # use "none" (with cookie_secure) only if frontend and API are cross-site
    session_days: int = 14
    server_keys_enabled: bool = False  # also use the GEMINI/OPENROUTER/GROQ keys above for every user
    ollama_enabled: bool = True

    cors_origins: str = "http://localhost:3000"
    provider_timeout_seconds: float = 60.0
    provider_max_retries: int = 2
    rate_limit_per_minute: int = 60
    log_level: str = "INFO"

    @field_validator("database_url")
    @classmethod
    def _async_driver(cls, v: str) -> str:
        """Hosting services hand out postgres:// or postgresql:// URLs; the app needs the asyncpg driver."""
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                return "postgresql+asyncpg://" + v[len(prefix):]
        return v

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
