"""Settings, read from environment variables and .env."""

from functools import lru_cache
from pathlib import Path

from pydantic import AnyHttpUrl, Field, field_validator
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
    # An order above this many rupees needs a second yes. Exactly this much does not.
    second_confirmation_above: int = Field(default=2000, ge=0)
    # How long the simulator leaves an order in each status.
    sim_step_seconds: float = Field(default=20, gt=0)

    # Where the deployed server is reached. /mcp refuses requests for any other host, except
    # localhost, with 421.
    public_host: str = "localhost"
    public_url: AnyHttpUrl = AnyHttpUrl("http://localhost:8000")

    @field_validator("public_host")
    @classmethod
    def _host_only(cls, value: str) -> str:
        # A URL here would match no request, and the deployed /mcp would answer only 421.
        if not value or "/" in value or ":" in value:
            raise ValueError("must be a host name only, such as api.example.com")
        return value

    @field_validator("database_url", "test_database_url")
    @classmethod
    def _use_psycopg(cls, value: str | None) -> str | None:
        return to_psycopg_url(value) if value else None


@lru_cache
def get_settings() -> Settings:
    return Settings()
