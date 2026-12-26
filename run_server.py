"""ENTRY POINT: the WhatsApp webhook server (experimental, off by default).

Run from the project root:
    python run_server.py
Listens on SERVER_HOST:SERVER_PORT, 127.0.0.1:8000 unless you change it in .env.
"""

import sys

from config import settings


def main() -> int:
    if not settings.whatsapp_enabled:
        print("The WhatsApp integration is off. Set WHATSAPP_ENABLED=true in .env to use it (see README, WhatsApp).")
        return 1
    if not settings.webhook_secret:
        print("WEBHOOK_SECRET is not set. Generate one with: openssl rand -hex 32")
        return 1

    import uvicorn

    from core.cli import config_warnings

    for warning in config_warnings():
        print(f"Warning: {warning}")
    uvicorn.run("whatsapp_server.webhook:app", host=settings.server_host, port=settings.server_port, reload=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
