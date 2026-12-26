"""Settings, read from environment variables and .env."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


def to_psycopg_url(url: str) -> str:
    """Neon and Supabase give postgres:// or postgresql://. SQLAlchemy needs the driver named."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url.removeprefix(prefix)
    if url.startswith("postgresql+psycopg://"):
        return url
    raise ValueError("must start with postgres:// or postgresql://")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        extra="ignore",
        hide_input_in_errors=True,  # an invalid URL must not print its password
    )

    database_url: str
    test_database_url: str | None = None

    # Used to estimate delivery time.
    delivery_speed_kmh: float = Field(default=25, gt=0)
    # When true, restaurants also stop taking orders outside opens_at to closes_at.
    enforce_open_hours: bool = False
    # How long the simulator leaves an order in each status.
    sim_step_seconds: float = Field(default=20, gt=0)

    @field_validator("database_url", "test_database_url")
    @classmethod
    def _use_psycopg(cls, value: str | None) -> str | None:
        return to_psycopg_url(value) if value else None


@lru_cache
def get_settings() -> Settings:
    return Settings()
