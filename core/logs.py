"""Logging setup shared by every entry point."""

import logging

from config import settings
from core.redaction import install_log_redaction


def setup_logging() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for name in ("jarvis", "core", "tools", "voice", "whatsapp_server"):
        logging.getLogger(name).setLevel(settings.log_level)
    # Libraries such as httpx log request URLs at INFO, and some URLs contain keys.
    install_log_redaction("uvicorn", "uvicorn.error", "uvicorn.access")
