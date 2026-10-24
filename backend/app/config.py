"""App settings, read from environment variables (and a local .env file in dev)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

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


@lru_cache
def get_settings() -> Settings:
    return Settings()
