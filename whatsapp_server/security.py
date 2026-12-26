"""Webhook signature verification + slowapi rate limiting.

Guards the one thing in this whole project that's exposed to the public
internet — see the Middleware section of the Tech Stack Guide.
"""

import hashlib
import hmac

from fastapi import HTTPException, Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from config import settings

limiter = Limiter(key_func=get_remote_address)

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
    `X-Webhook-Signature: sha256=<hex>` header computed as
    HMAC-SHA256(body, WEBHOOK_SECRET); WEBHOOK_SECRET must be the same value
    in this project's .env and in the bridge's environment.
    """
    if not settings.whatsapp_enabled or not settings.webhook_secret:
        raise HTTPException(status_code=503, detail="The WhatsApp integration is turned off")
    body = await _read_limited(request)
    signature_header = request.headers.get("x-webhook-signature", "")

    expected = hmac.new(settings.webhook_secret.encode(), body, hashlib.sha256).hexdigest()
    provided = signature_header.replace("sha256=", "")

    # Compare as bytes: comparing str raises TypeError (-> HTTP 500 instead of 401)
    # if the header contains a non-ASCII character.
    if not hmac.compare_digest(expected.encode(), provided.encode()):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")
    return body
