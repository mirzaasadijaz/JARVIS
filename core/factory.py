"""Builds the agent: loads the tools that work on this machine and wires in the middleware."""

import importlib
import logging
import os

from langchain.agents import create_agent

from config import settings
from core.middleware import build_middleware
from core.providers import fallback_models, make_model, primary_model_name
from core.redaction import redact_secrets

logger = logging.getLogger(__name__)

TOOL_MODULES = {
    "tools.weather": ("get_weather", "get_forecast"),
    "tools.desktop": ("take_screenshot", "click_at", "type_text", "press_key", "open_application", "read_clipboard", "write_clipboard"),
    "tools.whatsapp": ("send_whatsapp_message", "send_whatsapp_voice_note"),
    "tools.scheduling": ("set_alarm", "schedule_reminder", "list_reminders", "cancel_reminder"),
    "tools.memory": ("save_note", "search_notes", "list_notes", "delete_note"),
    "tools.gmail": ("send_email", "search_inbox"),
    "tools.social": ("post_to_instagram", "post_to_facebook_page"),
    "tools.research": ("search_wikipedia", "web_search"),
    "tools.maps": ("geocode", "get_directions"),
    "tools.browser": ("browser_navigate", "browser_click", "browser_type", "browser_get_text", "browser_get_html"),
    "tools.coding": ("read_file", "write_file", "apply_patch"),
    "tools.documents": ("ingest_local_file", "search_documents", "list_documents", "delete_document"),
}


def load_tools() -> tuple[list, dict[str, str]]:
    """(tools, {module: reason}). A module whose package is missing costs you its tools, not the assistant."""
    tools, failed = [], {}
    for module_name, names in TOOL_MODULES.items():
        try:
            module = importlib.import_module(module_name)
            tools += [getattr(module, name) for name in names]
        except Exception as exc:  # noqa: BLE001 - e.g. KeyError('DISPLAY') from a GUI library
            failed[module_name] = f"{type(exc).__name__}: {redact_secrets(str(exc))[:150]}"
            logger.warning("Skipping %s: %s", module_name, failed[module_name])
    return tools, failed


def _configure_tracing() -> None:
    """LangSmith reads environment variables. Off unless you asked for it and gave a key."""
    enabled = settings.langchain_tracing_v2 and bool(settings.langsmith_api_key)
    for name in ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2"):
        os.environ[name] = "true" if enabled else "false"
    if enabled:
        os.environ["LANGSMITH_API_KEY"] = settings.langsmith_api_key
        os.environ["LANGSMITH_PROJECT"] = settings.langchain_project


def build_agent(*, model=None, tools=None, checkpointer=None):
    """Everything is replaceable so tests can use a scripted model and a throwaway database."""
    _configure_tracing()
    fallbacks: tuple = ()
    if model is None:
        name = primary_model_name()
        model, fallbacks = make_model(name), fallback_models(name)
    if tools is None:
        tools, _ = load_tools()
    if checkpointer is None:
        from core.sessions import open_checkpointer

        checkpointer = open_checkpointer()
    return create_agent(
        model=model,
        tools=tools,
        middleware=build_middleware(model, fallbacks=fallbacks),
        checkpointer=checkpointer,
    )
