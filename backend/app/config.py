"""App settings, read from environment variables (and a local .env file in dev)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"
    database_url: str = "postgresql+psycopg://resume:resume@127.0.0.1:5432/resume"
    # "console" is readable in a terminal; "json" is for production log collectors.
    log_format: Literal["console", "json"] = "console"
    log_level: str = "INFO"

    # Compiler service (HLD §8). In dev it is reached through the compiler-proxy container.
    compiler_url: str = "http://127.0.0.1:8080"
    # The compiler kills a job at 10 s; leave headroom for queueing and transfer.
    compiler_timeout_s: float = 15.0
    # Content-addressed PDF cache (HLD §6.2, §12). A Docker volume in production.
    pdf_cache_dir: Path = Path("var/pdf-cache")

    # LLM (HLD §7.3). Without a key the app runs and AI endpoints answer 503.
    groq_api_key: SecretStr | None = None
    # Free on Groq, strict JSON-schema output. openai/gpt-oss-20b is faster and cheaper.
    llm_model: str = "openai/gpt-oss-120b"
    llm_timeout_s: float = 30.0
    # Hard cap on model calls per UTC day, across all users (T3.7). Protects the bill.
    ai_daily_call_cap: int = 200

    # GitHub REST API (T3.4). Optional: unauthenticated is 60 req/hr and public repos only.
    github_token: SecretStr | None = None

    # Adzuna job search (T5.5). Free key at developer.adzuna.com; without it the source is
    # skipped. Each search costs one call per keyword per page, so keep both small.
    adzuna_app_id: str | None = None
    adzuna_app_key: SecretStr | None = None
    adzuna_country: str = "in"  # in, gb, us, ... (the API's country code)
    adzuna_max_calls_per_search: int = 10


@lru_cache
def get_settings() -> Settings:
    return Settings()
