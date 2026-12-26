"""Decides what a WhatsApp sender may do, from their chat id alone.

A chat id is "<phone>@c.us" or, for accounts WhatsApp has moved to hidden ids,
"<number>@lid". The two number spaces are unrelated, so a plain phone number in
.env only ever matches @c.us, and an @lid has to be written out in full.
"""

import re
from enum import Enum

from config import settings


class Access(str, Enum):
    OWNER = "owner"
    CONTACT = "contact"
    NONE = "none"


def normalize_id(value: str) -> str:
    user, _, server = value.strip().lower().partition("@")
    return f"{re.sub(r'[^0-9]', '', user)}@{server or 'c.us'}"


def access_for(sender: str) -> Access:
    chat_id = normalize_id(sender)
    if not re.fullmatch(r"\d+@(c\.us|lid)", chat_id):
        return Access.NONE
    if chat_id in {normalize_id(i) for i in settings.owner_ids}:
        return Access.OWNER
    if settings.whatsapp_reply_policy == "everyone" or chat_id in {normalize_id(i) for i in settings.allowed_sender_ids}:
        return Access.CONTACT
    return Access.NONE
