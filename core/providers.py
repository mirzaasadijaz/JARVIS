"""Turns the configured API keys into chat models."""

import logging

from langchain.chat_models import init_chat_model

from config import settings

logger = logging.getLogger(__name__)

DEFAULT_MODELS = {
    "anthropic": "anthropic:claude-sonnet-5",
    "openai": "openai:gpt-5.4",
    "google": "google_genai:gemini-3.8-flash",
    # llama-3.3-70b-versatile, the earlier default, was shut down by Groq on 16 August 2026.
    "groq": "groq:openai/gpt-oss-120b",
}
_PROVIDER_OF_PREFIX = {"anthropic": "anthropic", "openai": "openai", "google_genai": "google", "groq": "groq"}


def primary_model_name() -> str:
    """JARVIS_MODEL if set, otherwise the default for the first configured key."""
    if settings.jarvis_model:
        prefix = settings.jarvis_model.split(":", 1)[0]
        if ":" not in settings.jarvis_model or prefix not in _PROVIDER_OF_PREFIX:
            raise ValueError(f"JARVIS_MODEL must look like provider:model, with provider one of {', '.join(_PROVIDER_OF_PREFIX)}.")
        settings.require(f"{_PROVIDER_OF_PREFIX[prefix]}_api_key")
        return settings.jarvis_model
    return DEFAULT_MODELS[settings.active_brain[0]]


def make_model(name: str):
    """The key is passed explicitly, so it never has to be exported to the process environment."""
    provider = _PROVIDER_OF_PREFIX[name.split(":", 1)[0]]
    return init_chat_model(
        name,
        api_key=getattr(settings, f"{provider}_api_key"),
        timeout=settings.model_timeout_seconds,
        max_retries=1,  # ModelRetryMiddleware does the retrying
    )


def fallback_models(primary: str) -> tuple:
    """Backup models, in the order you listed them. One that can't be created is skipped."""
    models = []
    for provider in settings.fallback_providers:
        name = DEFAULT_MODELS[provider]
        if name.split(":", 1)[0] == primary.split(":", 1)[0]:
            continue
        try:
            models.append(make_model(name))
        except Exception as exc:  # noqa: BLE001 - usually the provider's package isn't installed
            logger.warning("Fallback provider %s is unavailable: %s", provider, type(exc).__name__)
    return tuple(models)
