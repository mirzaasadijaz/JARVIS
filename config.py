"""
Loads every value from .env into a single typed, validated Settings object.

Usage:
    from config import settings
    settings.anthropic_api_key          # -> str | None
    settings.require("deepgram_api_key", "elevenlabs_api_key")

Every key is Optional at the type level, on purpose: which ones you need
depends on which features you use. The one thing that is always required is
at least one LLM "brain" key, checked when Settings() is constructed.
Everything else is checked lazily: call settings.require(...) at the top of
whichever tool needs it, so a missing key fails with a clear message at the
moment it is actually needed.

Secrets never appear in repr(settings) or in validation errors.

Two environment variables are read before anything else (tests use both):
    JARVIS_ENV_FILE   path of the .env file (default: <project>/.env)
    JARVIS_DATA_DIR   where conversations, notes and counters live (default: <project>/data)
"""

import os
from pathlib import Path
from typing import Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("JARVIS_DATA_DIR") or ROOT / "data").expanduser().resolve()

# Fields whose values must never be printed, logged or handed to a child process.
SECRET_FIELDS = (
    "anthropic_api_key",
    "openai_api_key",
    "google_api_key",
    "groq_api_key",
    "openweathermap_api_key",
    "deepgram_api_key",
    "elevenlabs_api_key",
    "jarvis_pin",
    "webhook_secret",
    "cloudflare_tunnel_token",
    "gmail_client_secret",
    "gmail_refresh_token",
    "voyage_api_key",
    "meta_app_secret",
    "meta_page_access_token",
    "serpapi_api_key",
    "google_maps_api_key",
    "langsmith_api_key",
)

Provider = Literal["anthropic", "openai", "google", "groq"]


def _split(value: Optional[str]) -> list[str]:
    return [item.strip() for item in (value or "").split(",") if item.strip()]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=os.environ.get("JARVIS_ENV_FILE") or ROOT / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,  # "KEY=" in .env means "not set", for every type
        extra="ignore",  # don't choke on unrelated env vars already in the shell
        hide_input_in_errors=True,  # a validation error must not print your API keys
    )

    # ---------------- the brain (at least one key) ----------------
    anthropic_api_key: Optional[str] = None
    openai_api_key: Optional[str] = None
    google_api_key: Optional[str] = None
    groq_api_key: Optional[str] = None
    jarvis_model: Optional[str] = None  # e.g. "anthropic:claude-sonnet-5"; default depends on the key
    jarvis_fallback_providers: Optional[str] = None  # e.g. "groq,google"; off unless you list some

    # ---------------- weather ----------------
    openweathermap_api_key: Optional[str] = None

    # ---------------- voice ----------------
    deepgram_api_key: Optional[str] = None
    elevenlabs_api_key: Optional[str] = None
    jarvis_pin: Optional[str] = None
    voice_idle_lock_seconds: int = Field(default=300, ge=30, le=86400)

    # ---------------- WhatsApp (experimental, off by default) ----------------
    whatsapp_enabled: bool = False
    whatsapp_bridge_url: str = "http://127.0.0.1:3001"
    webhook_secret: Optional[str] = None
    jarvis_owner_number: Optional[str] = None
    whatsapp_allowed_senders: Optional[str] = None
    whatsapp_reply_policy: Literal["allowlist", "everyone"] = "allowlist"
    whatsapp_max_sends_per_hour: int = Field(default=10, ge=1, le=60)
    cloudflare_tunnel_token: Optional[str] = None

    # ---------------- email ----------------
    gmail_client_id: Optional[str] = None
    gmail_client_secret: Optional[str] = None
    gmail_refresh_token: Optional[str] = None

    # ---------------- memory / embeddings ----------------
    voyage_api_key: Optional[str] = None

    # ---------------- social media ----------------
    meta_app_id: Optional[str] = None
    meta_app_secret: Optional[str] = None
    meta_page_access_token: Optional[str] = None
    instagram_business_account_id: Optional[str] = None
    meta_graph_version: str = Field(default="v26.0", pattern=r"^v\d+\.\d+$")

    # ---------------- research & maps ----------------
    serpapi_api_key: Optional[str] = None
    google_maps_api_key: Optional[str] = None

    # ---------------- observability ----------------
    # Tracing uploads whole conversations to LangSmith, so it is opt-in.
    langsmith_api_key: Optional[str] = None
    langchain_tracing_v2: bool = False
    langchain_project: str = "jarvis"

    # ---------------- safety limits ----------------
    jarvis_file_roots: Optional[str] = None  # folders the file tools may touch (comma separated)
    jarvis_allowed_apps: Optional[str] = None  # if set, open_application only accepts these names
    max_model_calls: int = Field(default=20, ge=1, le=100)
    max_tool_calls: int = Field(default=25, ge=1, le=100)
    turn_timeout_seconds: int = Field(default=180, ge=10, le=3600)
    model_timeout_seconds: int = Field(default=60, ge=5, le=600)
    max_tool_output_chars: int = Field(default=12000, ge=500, le=200000)
    context_trigger_tokens: int = Field(default=8000, ge=1000, le=500000)
    daily_cost_cap_usd: float = Field(default=5.0, ge=0)
    redact_emails: Optional[bool] = None  # unset = redact unless Gmail is set up (send_email needs addresses)

    # ---------------- general app config ----------------
    jarvis_owner_name: str = "Asad"
    environment: str = "development"
    log_level: str = "INFO"
    timezone: str = "Asia/Karachi"
    server_host: str = "127.0.0.1"
    server_port: int = Field(default=8000, ge=1, le=65535)

    # -----------------------------------------------------------------
    # Validation & helpers
    # -----------------------------------------------------------------

    @field_validator("log_level")
    @classmethod
    def _known_log_level(cls, value: str) -> str:
        if value.upper() not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR or CRITICAL")
        return value.upper()

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except Exception:  # noqa: BLE001 - zoneinfo raises several types for bad names
            raise ValueError("TIMEZONE must be an IANA name such as Asia/Karachi") from None
        return value

    @field_validator("whatsapp_bridge_url")
    @classmethod
    def _http_url(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("WHATSAPP_BRIDGE_URL must start with http:// or https://")
        return value

    @field_validator("jarvis_fallback_providers")
    @classmethod
    def _known_providers(cls, value: Optional[str]) -> Optional[str]:
        unknown = set(_split(value)) - {"anthropic", "openai", "google", "groq"}
        if unknown:
            raise ValueError("JARVIS_FALLBACK_PROVIDERS may only list anthropic, openai, google, groq")
        return value

    @model_validator(mode="after")
    def _check_brain_key_present(self) -> "Settings":
        if not any((self.anthropic_api_key, self.openai_api_key, self.google_api_key, self.groq_api_key)):
            raise ValueError(
                "No brain configured. Set one of ANTHROPIC_API_KEY, OPENAI_API_KEY, "
                "GOOGLE_API_KEY, or GROQ_API_KEY in .env (see .env.example)."
            )
        return self

    def __repr_args__(self):
        for name, value in super().__repr_args__():
            yield name, ("***" if value else value) if name in SECRET_FIELDS else value

    @property
    def active_brain(self) -> tuple[str, str]:
        """(provider_name, key) for the first configured brain, in order of preference."""
        for provider in ("anthropic", "openai", "google", "groq"):
            key = getattr(self, f"{provider}_api_key")
            if key:
                return provider, key
        raise RuntimeError("unreachable: _check_brain_key_present guarantees one exists")

    @property
    def fallback_providers(self) -> list[str]:
        """Providers you opted in to as backups, limited to those that have a key."""
        return [p for p in _split(self.jarvis_fallback_providers) if getattr(self, f"{p}_api_key")]

    @property
    def file_roots(self) -> list[Path]:
        """Folders the file tools may use. Default: data/workspace only."""
        roots = _split(self.jarvis_file_roots)
        if not roots:
            return [DATA_DIR / "workspace"]
        return [(Path(r).expanduser() if Path(r).expanduser().is_absolute() else ROOT / r).resolve() for r in roots]

    @property
    def allowed_apps(self) -> list[str]:
        return _split(self.jarvis_allowed_apps)

    @property
    def owner_ids(self) -> list[str]:
        return _split(self.jarvis_owner_number)

    @property
    def allowed_sender_ids(self) -> list[str]:
        return _split(self.whatsapp_allowed_senders)

    @property
    def should_redact_emails(self) -> bool:
        return self.redact_emails if self.redact_emails is not None else not self.gmail_refresh_token

    def secret_values(self) -> list[str]:
        """Every configured secret, so logging can strip them (short values would match ordinary text)."""
        values = (getattr(self, name) for name in SECRET_FIELDS if name != "jarvis_pin")
        return [v for v in values if v and len(v) >= 8]

    def missing(self, *field_names: str) -> list[str]:
        return [name for name in field_names if not getattr(self, name, None)]

    def require(self, *field_names: str) -> None:
        """Fails with a message naming exactly which settings are missing."""
        missing = self.missing(*field_names)
        if missing:
            raise ValueError(
                f"Missing required setting(s): {', '.join(missing)}. "
                f"Add them to .env (see .env.example for what each one is and where to get it)."
            )


def ensure_data_dir() -> Path:
    """Creates the data folder readable only by you (chmod is a no-op on Windows)."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        DATA_DIR.chmod(0o700)
    except OSError:
        pass
    return DATA_DIR


settings = Settings()
