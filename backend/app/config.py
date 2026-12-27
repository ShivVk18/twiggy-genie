"""Settings, read from environment variables and .env."""

from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

from pydantic import AnyHttpUrl, Field, SecretStr, field_validator, model_validator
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

    # A scheduled order is delivered at least this many minutes, and at most this many days, ahead.
    schedule_min_minutes: int = Field(default=60, ge=1)
    schedule_max_days: int = Field(default=7, ge=1, le=30)
    # Protects POST /internal/release-due, which an outside timer calls. Without it, it is off.
    release_secret: SecretStr | None = None

    # New guests one IP address may start in an hour.
    guests_per_hour: int = Field(default=20, ge=1)
    # Test tokens one IP address may get in an hour. High, so that it never blocks a test run.
    eval_tokens_per_hour: int = Field(default=2000, ge=1)

    # The AI model behind the chat. Any OpenAI-compatible provider works.
    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_api_key: str | None = None
    groq_api_key: str | None = None  # used when llm_api_key is not set
    llm_model: str = "openai/gpt-oss-120b"
    # How long a reasoning model thinks. Leave it empty for a provider that does not know it.
    llm_reasoning_effort: str = "low"
    # US dollars per million tokens, for the cost saved with each message.
    llm_input_price: float = Field(default=0.15, ge=0)
    llm_output_price: float = Field(default=0.60, ge=0)

    # Voice. The second provider is used when the first one fails. Empty means none.
    stt_provider: Literal["sarvam", "groq"] = "sarvam"
    stt_fallback: Literal["sarvam", "groq", ""] = "groq"
    sarvam_api_key: str | None = None
    sarvam_stt_model: str = "saaras:v4"
    groq_stt_model: str = "whisper-large-v3-turbo"
    sarvam_tts_model: str = "bulbul:v4-flash"
    sarvam_tts_speaker: str = "sunny_enhi_customer"  # speaks English and Hindi mixed
    # For everybody together, from midnight to midnight in India.
    voice_stt_minutes_per_day: float = Field(default=60, ge=0)
    voice_tts_replies_per_day: int = Field(default=100, ge=0)
    # For one user in any 60 minutes.
    voice_stt_per_user_hour: int = Field(default=30, ge=0)
    voice_tts_per_user_hour: int = Field(default=30, ge=0)
    # Prices without tax, for the estimated cost.
    sarvam_stt_rupees_per_minute: float = Field(default=0.49, ge=0)
    sarvam_tts_rupees_per_1000: float = Field(default=2.0, ge=0)  # characters
    groq_stt_usd_per_hour: float = Field(default=0.04, ge=0)
    usd_in_rupees: float = Field(default=90, gt=0)

    # Where the deployed server is reached. /mcp refuses requests for any other host, except
    # localhost, with 421.
    public_host: str = "localhost"
    public_url: AnyHttpUrl = AnyHttpUrl("http://localhost:8000")
    # Only when the website is hosted apart from this server, such as on Vercel. Both then work.
    website_url: AnyHttpUrl | None = None
    # The login cookie is sent only over HTTPS. Turn this off for http://localhost, never elsewhere.
    cookie_secure: bool = True

    @field_validator("release_secret")
    @classmethod
    def _long_enough(cls, value: SecretStr | None) -> SecretStr | None:
        if value is None or not value.get_secret_value():
            return None  # RELEASE_SECRET= in .env means none, and never an empty password
        if len(value.get_secret_value()) < 16:
            raise ValueError("must have at least 16 characters")
        return value

    @field_validator("website_url", mode="before")
    @classmethod
    def _empty_is_none(cls, value: object) -> object:
        return value or None

    @field_validator("public_host")
    @classmethod
    def _host_only(cls, value: str) -> str:
        # A URL here would match no request, and the deployed /mcp would answer only 421.
        if not value or "/" in value or ":" in value:
            raise ValueError("must be a host name only, such as api.example.com")
        return value

    @property
    def is_local(self) -> bool:
        return self.public_host in {"localhost", "127.0.0.1"}

    @model_validator(mode="after")
    def _plain_http_only_on_localhost(self) -> Self:
        if not self.cookie_secure and not self.is_local:
            raise ValueError("COOKIE_SECURE=false is only for localhost. Remove it")
        return self

    @field_validator("database_url", "test_database_url")
    @classmethod
    def _use_psycopg(cls, value: str | None) -> str | None:
        return to_psycopg_url(value) if value else None


@lru_cache
def get_settings() -> Settings:
    return Settings()
