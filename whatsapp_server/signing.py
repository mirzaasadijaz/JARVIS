"""Signs and checks the HTTP requests between Jarvis and the WhatsApp bridge.

The signature covers "<timestamp in ms>.<body>" with WEBHOOK_SECRET. A request that is
too old, or was already accepted once, is refused, so a recorded one cannot be replayed.
whatsapp_bridge/signing.js does the same on the other side: change both together.
"""

import hashlib
import hmac
import threading
import time

MAX_AGE_SECONDS = 300


def sign(secret: str, body: bytes, timestamp: str) -> str:
    return "sha256=" + hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()


class ReplayGuard:
    """Accepts each correctly signed, recent request exactly once."""

    def __init__(self):
        self._seen: dict[str, float] = {}  # signature -> when it can be forgotten
        self._lock = threading.Lock()

    def accept(self, secret: str, body: bytes, timestamp: str, signature: str) -> bool:
        expected = sign(secret, body, timestamp)
        # Compare as bytes: comparing str raises TypeError if the header contains a non-ASCII character.
        if not hmac.compare_digest(expected.encode(), signature.encode()):
            return False
        if not (timestamp.isascii() and timestamp.isdigit()):
            return False
        now, sent = time.time(), int(timestamp) / 1000
        if abs(now - sent) > MAX_AGE_SECONDS:
            return False
        with self._lock:
            self._seen = {s: until for s, until in self._seen.items() if until > now}
            if expected in self._seen:
                return False
            self._seen[expected] = sent + MAX_AGE_SECONDS + 1
        return True
