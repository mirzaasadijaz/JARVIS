"""Webhook signature verification + slowapi rate limiting.

Guards the one thing in this whole project that's exposed to the public
internet — see the Middleware section of the Tech Stack Guide.
"""

from fastapi import HTTPException, Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from config import settings
from whatsapp_server.signing import ReplayGuard

limiter = Limiter(key_func=get_remote_address)
_guard = ReplayGuard()

# The bridge sends attachments of up to MAX_MEDIA_MB (25 by default) as base64, which adds a third.
MAX_BODY_BYTES = 40 * 1024 * 1024


async def _read_limited(request: Request) -> bytes:
    """Reads the body, giving up as soon as it is too large instead of filling the memory."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            raise HTTPException(status_code=413, detail="Payload too large")
    return bytes(body)


async def verify_webhook_signature(request: Request) -> bytes:
    """FastAPI dependency — reject any request missing a valid signature.

    The WhatsApp bridge (whatsapp_bridge/server.js) sends an
    `X-Webhook-Timestamp` and an `X-Webhook-Signature` header (see
    whatsapp_server/signing.py); WEBHOOK_SECRET must be the same value in
    this project's .env and in the bridge's environment.
    """
    if not settings.whatsapp_enabled or not settings.webhook_secret:
        raise HTTPException(status_code=503, detail="The WhatsApp integration is turned off")
    body = await _read_limited(request)
    timestamp = request.headers.get("x-webhook-timestamp", "")
    signature = request.headers.get("x-webhook-signature", "")
    if not _guard.accept(settings.webhook_secret, body, timestamp, signature):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")
    return body
