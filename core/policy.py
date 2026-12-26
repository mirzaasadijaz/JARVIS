"""The permission table: one row per tool, and the only place permissions are decided.

A tool without a row here is refused, so adding a tool means deciding its
permissions. docs/TOOLS.md is generated from this table (run_cli.py tools --markdown).
"""

from dataclasses import dataclass
from typing import Optional

from config import settings
from core.turn import Channel, Principal, Turn


@dataclass(frozen=True)
class ToolPolicy:
    group: str
    effect: str  # what it can do, in a few words
    confirm: bool = False  # a person must approve every call
    contact_ok: bool = False  # people other than the owner may trigger it
    local_only: bool = False  # refused over WhatsApp, even for the owner
    private: bool = False  # its result contains your private data
    untrusted: bool = False  # its result was written by someone else
    confirm_after: tuple = ()  # also needs approval once the conversation holds all these kinds of data
    retry: bool = False  # safe to repeat after a network error
    timeout: int = 30  # seconds for the whole call, retries included
    requires: tuple = ()  # settings that must be set


P = ToolPolicy
_GMAIL = ("gmail_client_id", "gmail_client_secret", "gmail_refresh_token")
_WHATSAPP = ("whatsapp_enabled", "webhook_secret")

POLICIES: dict[str, ToolPolicy] = {
    # weather
    "get_weather": P("Weather", "reads a public API", contact_ok=True, retry=True, requires=("openweathermap_api_key",)),
    "get_forecast": P("Weather", "reads a public API", contact_ok=True, retry=True, requires=("openweathermap_api_key",)),
    # desktop
    "take_screenshot": P("Desktop", "reads your screen", local_only=True, private=True, untrusted=True),
    "click_at": P("Desktop", "controls the mouse", confirm=True, local_only=True),
    "type_text": P("Desktop", "controls the keyboard", confirm=True, local_only=True, timeout=60),
    "press_key": P("Desktop", "controls the keyboard", confirm=True, local_only=True),
    "open_application": P("Desktop", "starts a program", confirm=True, local_only=True),
    "read_clipboard": P("Desktop", "reads your clipboard", confirm=True, local_only=True, private=True, untrusted=True),
    "write_clipboard": P("Desktop", "replaces your clipboard", confirm=True, local_only=True),
    # whatsapp
    "send_whatsapp_message": P("WhatsApp", "sends a message as you", confirm=True, timeout=45, requires=_WHATSAPP),
    "send_whatsapp_voice_note": P("WhatsApp", "sends a message as you", confirm=True, timeout=120, requires=_WHATSAPP + ("elevenlabs_api_key",)),
    # scheduling
    "set_alarm": P("Scheduling", "adds a local alarm"),
    "schedule_reminder": P("Scheduling", "adds a local reminder"),
    "list_reminders": P("Scheduling", "reads local reminders", private=True),
    "cancel_reminder": P("Scheduling", "removes a local reminder"),
    # memory
    "save_note": P("Memory", "stores a note", confirm_after=("untrusted",), requires=("voyage_api_key",)),
    "search_notes": P("Memory", "reads your notes", private=True, retry=True, requires=("voyage_api_key",)),
    "list_notes": P("Memory", "reads your notes", private=True, requires=("voyage_api_key",)),
    "delete_note": P("Memory", "deletes a note", confirm=True, requires=("voyage_api_key",)),
    # email
    "send_email": P("Email", "sends an email as you", confirm=True, timeout=60, requires=_GMAIL),
    "search_inbox": P("Email", "reads your inbox", private=True, untrusted=True, retry=True, timeout=60, requires=_GMAIL),
    # social
    "post_to_instagram": P("Social", "publishes a public post", confirm=True, timeout=90, requires=("meta_page_access_token", "instagram_business_account_id")),
    "post_to_facebook_page": P("Social", "publishes a public post", confirm=True, timeout=60, requires=("meta_page_access_token",)),
    # research
    "search_wikipedia": P("Research", "reads a public site", contact_ok=True, untrusted=True, retry=True),
    "web_search": P("Research", "reads a public API", untrusted=True, retry=True, timeout=45, requires=("serpapi_api_key",)),
    # maps
    "geocode": P("Maps", "reads a public API", contact_ok=True, retry=True, timeout=45),
    "get_directions": P("Maps", "reads a public API", contact_ok=True, retry=True, timeout=60),
    # browser
    "browser_navigate": P("Browser", "opens a public web page", confirm_after=("private", "untrusted"), timeout=60),
    "browser_click": P("Browser", "clicks on a web page", confirm=True, timeout=45),
    "browser_type": P("Browser", "types into a web page", confirm=True, timeout=45),
    "browser_get_text": P("Browser", "reads the open page", untrusted=True, timeout=45),
    "browser_get_html": P("Browser", "reads the open page", untrusted=True, timeout=45),
    # files
    "read_file": P("Files", "reads allowed folders", private=True, untrusted=True),
    "write_file": P("Files", "writes in allowed folders", confirm=True),
    "apply_patch": P("Files", "edits in allowed folders", confirm=True),
    # documents
    "ingest_local_file": P("Documents", "indexes a file from allowed folders", private=True, timeout=180, requires=("voyage_api_key",)),
    "search_documents": P("Documents", "reads indexed files", private=True, untrusted=True, retry=True, requires=("voyage_api_key",)),
    "list_documents": P("Documents", "reads indexed file names", private=True, untrusted=True, requires=("voyage_api_key",)),
    "delete_document": P("Documents", "removes a file from the index", confirm=True, requires=("voyage_api_key",)),
}


def denial_reason(name: str, turn: Turn, policies: Optional[dict] = None) -> Optional[str]:
    """Why this tool may not run in this turn, or None if it may (confirmation is separate)."""
    policy = (POLICIES if policies is None else policies).get(name)
    if policy is None:
        return f"'{name}' is not a permitted tool."
    if turn.principal is not Principal.OWNER and not policy.contact_ok:
        return f"'{name}' is only available to {settings.jarvis_owner_name}."
    if policy.local_only and turn.channel is Channel.WHATSAPP:
        return f"'{name}' only works at the Jarvis computer, not over WhatsApp."
    missing = settings.missing(*policy.requires)
    if missing:
        return f"'{name}' is not set up. Missing in .env: {', '.join(m.upper() for m in missing)}."
    return None
