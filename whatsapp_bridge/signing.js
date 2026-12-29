"use strict";

/**
 * Signs and checks the HTTP requests between Jarvis and this bridge.
 *
 * The signature covers "<timestamp in ms>.<body>" with WEBHOOK_SECRET. A request that is too old,
 * or was already accepted once, is refused, so a recorded one cannot be replayed.
 * whatsapp_server/signing.py does the same on the other side: change both together.
 */

const crypto = require("crypto");

const MAX_AGE_MS = 300_000;

function sign(secret, body, timestamp) {
  return "sha256=" + crypto.createHmac("sha256", secret).update(`${timestamp}.`).update(body).digest("hex");
}

/** Returns accept(body, timestamp, signature): true once for each correctly signed, recent request. */
function createReplayGuard(secret) {
  const seen = new Map(); // signature -> when it can be forgotten
  return function accept(body, timestamp, signature) {
    const expected = sign(secret, body, String(timestamp || ""));
    const a = Buffer.from(expected);
    const b = Buffer.from(String(signature || ""));
    if (a.length !== b.length || !crypto.timingSafeEqual(a, b)) return false;
    if (!/^\d+$/.test(String(timestamp))) return false;
    const now = Date.now();
    if (Math.abs(now - Number(timestamp)) > MAX_AGE_MS) return false;
    for (const [key, until] of seen) if (until <= now) seen.delete(key);
    if (seen.has(expected)) return false;
    seen.set(expected, Number(timestamp) + MAX_AGE_MS + 1000);
    return true;
  };
}

module.exports = { sign, createReplayGuard, MAX_AGE_MS };
