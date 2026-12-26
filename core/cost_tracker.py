"""A daily spend cap so a looping bug can't quietly rack up a bill.

No LLM provider exposes real-time spend, so this estimates cost from the token
counts each response reports. CostMiddleware records every agent model call and
PolicyMiddleware checks the cap before each one. Not counted: the model calls that
write conversation summaries, speech services and embeddings. Resets at midnight.
"""

import json
import logging
import os
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

from config import DATA_DIR, ensure_data_dir, settings

logger = logging.getLogger(__name__)

STATE_PATH = DATA_DIR / "cost_tracker.json"
_lock = threading.Lock()

# $ per million tokens (input, output), checked December 2026. Providers change these.
RATES = {
    "claude-sonnet-5": (2.0, 10.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-sonnet-5-6": (2.0, 10.0),
    "claude-haiku-4-5": (1.0, 5.0),
    "gpt-5.4": (2.5, 15.0),
    "gemini-3.8-flash": (1.5, 7.5),  # the price from 1 January 2027; half that before
    "openai/gpt-oss-120b": (0.15, 0.60),
}
# A model that isn't listed is priced high, so the cap triggers early instead of never.
UNKNOWN_RATE = (5.0, 25.0)


class BudgetExceeded(RuntimeError):
    """Today's estimated spend reached DAILY_COST_CAP_USD."""


def _today() -> str:
    return str(datetime.now(ZoneInfo(settings.timezone)).date())


def rate_for(model: str) -> tuple[float, float]:
    name = model.split(":", 1)[-1].removeprefix("models/")
    return RATES.get(name, UNKNOWN_RATE)


def _load_state() -> dict:
    fresh = {"date": _today(), "spend_usd": 0.0}
    try:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if state["date"] == fresh["date"]:
            return {"date": state["date"], "spend_usd": float(state["spend_usd"])}
    except FileNotFoundError:
        pass
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.warning("Cost counter was unreadable and starts at 0: %s", type(exc).__name__)
    return fresh


def _save_state(state: dict) -> None:
    ensure_data_dir()
    tmp = STATE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(state), encoding="utf-8")
    os.replace(tmp, STATE_PATH)


def spent_today() -> float:
    with _lock:
        return _load_state()["spend_usd"]


def record_usage(model: str, input_tokens: int, output_tokens: int) -> float:
    """Call after each LLM response. Returns today's running total in USD."""
    input_rate, output_rate = rate_for(model)
    cost = (input_tokens * input_rate + output_tokens * output_rate) / 1_000_000
    with _lock:
        state = _load_state()
        state["spend_usd"] += cost
        _save_state(state)
    return state["spend_usd"]


def check_within_budget() -> None:
    """Raises BudgetExceeded once today's estimate reaches the cap."""
    spent = spent_today()
    if spent >= settings.daily_cost_cap_usd:
        raise BudgetExceeded(
            f"The daily cost cap of ${settings.daily_cost_cap_usd:.2f} is reached (about ${spent:.2f} spent today). "
            f"Raise DAILY_COST_CAP_USD in .env if this is expected."
        )
