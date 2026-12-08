"""App settings, read from environment variables (or a .env file)."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Postgres in production (e.g. Supabase): postgresql+psycopg://user:pass@host:5432/db
    # SQLite is used for local development when nothing is set.
    database_url: str = "sqlite:///./future_self.db"

    # Secret used to sign our own session tokens (JWT). Must be long and random in production.
    jwt_secret: str = "dev-only-change-me-dev-only-change-me"
    jwt_days: int = 30

    # OAuth client ID from Google Cloud Console (Credentials -> OAuth client ID -> Web application).
    google_client_id: str = ""
    

    # Lets you log in with just an email while developing. Never enable in production.
    dev_login: bool = False
    gemini_api_key: str = ""
    llm_model: str = "gemini-flash-lite-latest"
    # Gemini price in US dollars per 1 million tokens (fill in .env from Google's pricing page)
    llm_price_in_per_m: float = 0.0
    llm_price_out_per_m: float = 0.0
    # Embeddings (long-term memory): model, vector size, and price per 1M input tokens
    embed_model: str = "gemini-embedding-001"
    embed_dims: int = 768
    llm_price_embed_per_m: float = 0.0
    # Also write the JSON log lines to this file (for evals/perf.py). Empty = terminal only.
    log_file: str = ""
    # Per-user chat limits, so one person can't burn the whole Gemini budget.
    chat_limit_per_hour: int = 40
    chat_limit_per_day: int = 200
    # Comma-separated emails allowed to see GET /admin/stats (usage numbers). Empty = nobody.
    admin_emails: str = ""
    # Comma-separated list of front-end origins allowed to call the API.
    cors_origins: str = "http://localhost:8000,http://127.0.0.1:8000"

    @property
    def admin_list(self) -> set[str]:
        return {e.strip().lower() for e in self.admin_emails.split(",") if e.strip()}

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
