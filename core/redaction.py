"""Keeps secrets and personal identifiers out of logs, error texts and tool results."""

import logging
import re

from config import settings

_KEY_SHAPES = re.compile(
    r"(sk-[A-Za-z0-9_-]{16,}|gsk_[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_-]{30,}|EAA[A-Za-z0-9]{24,}"
    r"|gh[pousr]_[A-Za-z0-9]{20,}|xox[abprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----)"
)
_KEY_IN_URL = re.compile(r"(?i)\b(appid|api_?key|key|access_token|refresh_token|token|client_secret|password)=([^&\s\"']+)")
_BEARER = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}")
_PHONE_OR_CHAT_ID = re.compile(r"(?<![\w.])\+?\d{6,}(\d{4})(@(?:c\.us|lid|g\.us))?(?![\w])")
_EMAIL = re.compile(r"\b[\w.+-]+@(?!(?:c|g)\.us\b)([\w-]+\.)+[A-Za-z]{2,}\b")


def redact_secrets(text: str) -> str:
    """Removes API keys and tokens. Safe on any text; ordinary words are left alone."""
    for secret in settings.secret_values():
        text = text.replace(secret, "[secret]")
    text = _KEY_SHAPES.sub("[secret]", text)
    text = _KEY_IN_URL.sub(r"\1=[secret]", text)
    return _BEARER.sub("Bearer [secret]", text)


def contains_secret(text: str) -> bool:
    return bool(_KEY_SHAPES.search(text)) or any(s in text for s in settings.secret_values())


def redact_for_log(text: str) -> str:
    """redact_secrets, plus phone numbers (last 4 digits kept) and email addresses."""
    text = redact_secrets(text)
    text = _PHONE_OR_CHAT_ID.sub(lambda m: f"***{m.group(1)}{m.group(2) or ''}", text)
    return _EMAIL.sub("[email]", text)


def mask_id(chat_id: str) -> str:
    """'923001234567@c.us' -> '***4567@c.us': enough to tell people apart in a log."""
    user, at, server = chat_id.partition("@")
    return f"***{user[-4:]}{at}{server}"


class RedactingFilter(logging.Filter):
    """Rewrites each record once, before any handler formats it."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name == "uvicorn.access" and isinstance(record.args, tuple):
            # uvicorn's own formatter needs the separate values, so clean them one by one.
            record.args = tuple(redact_for_log(a) if isinstance(a, str) else a for a in record.args)
        else:
            record.msg = redact_for_log(record.getMessage())
            record.args = ()
        if record.exc_info:
            # Render the traceback here so it can be redacted too.
            record.exc_text = redact_for_log(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        return True


def install_log_redaction(*logger_names: str) -> None:
    """Filters on a logger only see its own records, so handlers of the root logger get one too."""
    targets = [logging.getLogger(name) for name in logger_names] + list(logging.getLogger().handlers)
    for target in targets:
        if not any(isinstance(f, RedactingFilter) for f in target.filters):
            target.addFilter(RedactingFilter())
