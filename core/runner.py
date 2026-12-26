"""ask_jarvis(): the one safe way for WhatsApp / voice / terminal to talk to the agent.

Calling `agent.invoke(...)` and reading `result["messages"][-1].content` (what the
webhook and the voice loop used to do) breaks in three ways, each of which ended in
an exception or an empty WhatsApp message:

1. Human-in-the-loop pauses.  Sensitive tools (send_whatsapp_message, send_email,
   write_file, ...) are wrapped in HumanInTheLoopMiddleware, which PAUSES the run and
   waits for an approve / edit / reject decision. WhatsApp and the voice loop have no
   way to ask, so the run simply stopped: invoke() returned an empty AIMessage, and the
   paused tool call stayed in the saved conversation. On that thread's NEXT message the
   model was handed a tool call that never got a result - something LLM APIs reject -
   so a single "send a message to Ahmed" request broke that conversation for good.
   Here a pause is answered with a "reject": the model tells the user the action needs
   their confirmation (exactly what the system prompt in core/agent.py asks for) and
   the thread stays healthy. Threads already stuck in that state are healed first.

2. `.content` is not always a string.  Newer Gemini / Claude integrations return a list
   of content blocks. Passing that to WhatsApp, or to text-to-speech, fails.

3. The "last message" is not always a reply (it can be a tool call with no text), and
   an old reply must never be re-sent. Only text produced after the newest user message
   counts.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Callable, Optional

from langgraph.errors import GraphRecursionError
from langgraph.types import Command

from config import settings
from core.cost_tracker import BudgetExceeded
from core.turn import Channel, Principal, ToolEvent, Turn, TurnTimeout, reset_turn, set_turn

logger = logging.getLogger(__name__)

# How many times in a row a pause may be answered within one message. The model can in
# principle ask for another sensitive tool right after being refused the first. With a
# person answering, a task may legitimately need several approvals in a row.
MAX_APPROVAL_ROUNDS = 3
MAX_INTERACTIVE_ROUNDS = 15

# Each loop of the agent passes through about a dozen graph steps (one per middleware hook).
# This is the last line of defence; the per-message call limits normally stop a loop first.
_STEPS_PER_LOOP = 15

GENERIC_ERROR = "Sorry, something went wrong on my side, so I couldn't answer that. Please try again in a moment."
STOPPED_LOOP = "I stopped because this was taking too many steps. Try asking for a smaller part of it."

DEFAULT_DECLINE_MESSAGE = (
    "Not approved: this action can't be confirmed from here. Tell the user in one short "
    "sentence that it needs their explicit confirmation on the Jarvis computer, and do not "
    "retry it."
)

# decide(action_requests) -> one decision dict per request, e.g. {"type": "approve"}
# or {"type": "reject", "message": "..."}.
Decider = Callable[[list], list]


def message_text(content: Any) -> str:
    """Flatten a LangChain message's .content (str, or a list of content blocks) to plain text."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type", "text") == "text" and isinstance(block.get("text"), str):
                parts.append(block["text"])  # skips "thinking" / "tool_use" / image blocks
        return "".join(parts)
    return str(content)


def _final_reply(result: Any) -> str:
    """The agent's text for THIS turn: the newest non-empty AI text after the latest user message."""
    messages = result.get("messages", []) if isinstance(result, dict) else []
    for message in reversed(messages):
        kind = getattr(message, "type", "")
        if kind == "human":
            break
        if kind == "ai":
            text = message_text(message.content).strip()
            if text:
                return text
    return ""


def _action_requests(interrupt: Any) -> list:
    value = getattr(interrupt, "value", None)
    return list(value.get("action_requests", [])) if isinstance(value, dict) else []


def _resume_command(pending: list, decide: Decider) -> Optional[Command]:
    """Builds the Command that answers every pending approval, or None if a pause isn't one we understand."""
    answers = {}
    for interrupt in pending:
        requests = _action_requests(interrupt)
        if not requests:
            return None  # not a human-in-the-loop approval: nothing safe to resume with
        answers[getattr(interrupt, "id", None)] = {"decisions": decide(requests)}
    if len(pending) == 1:
        return Command(resume=next(iter(answers.values())))
    return Command(resume=answers)  # several simultaneous pauses are resumed by interrupt id


def _settle(agent: Any, config: dict, result: Any, decide: Decider, rounds: int = MAX_APPROVAL_ROUNDS) -> Any:
    """Keeps answering approval pauses until the run produces a final answer."""
    for _ in range(rounds):
        pending = result.get("__interrupt__") if isinstance(result, dict) else None
        if not pending:
            return result
        command = _resume_command(list(pending), decide)
        if command is None:
            return result
        result = agent.invoke(command, config=config)
    if isinstance(result, dict) and result.get("__interrupt__"):
        logger.warning("Agent is still waiting for approval after %d rounds; the next message will clear it.", rounds)
    return result


def friendly_error(exc: BaseException) -> str:
    """A sentence for the owner. Never contains the raw error, which can hold keys or prompts."""
    if isinstance(exc, (BudgetExceeded, TurnTimeout)):
        return str(exc)
    if isinstance(exc, GraphRecursionError):
        return STOPPED_LOOP
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if status in (401, 403):
        return "The AI provider rejected the API key. Check it in .env."
    if status == 429:
        return "The AI provider's rate limit or quota is used up. Try again later."
    return GENERIC_ERROR


def ask_jarvis(
    agent: Any,
    text: str,
    thread_id: str,
    *,
    principal: Principal = Principal.CONTACT,
    channel: Channel = Channel.WHATSAPP,
    decline_message: str = DEFAULT_DECLINE_MESSAGE,
    on_interrupt: Optional[Decider] = None,
    on_event: Optional[Callable[[ToolEvent], None]] = None,
) -> str:
    """Sends `text` to the agent on `thread_id` and returns its reply as plain text ("" if none).

    principal: who is asking. Defaults to the least privileged, so a caller that forgets
    it cannot hand a stranger your tools.
    on_interrupt: optional callback that asks a person to approve sensitive actions.
    Without one, every sensitive action is declined.
    on_event: optional callback told when each tool starts and ends (for a status display).
    May raise whatever the agent raises (LLM outage, quota ...): callers report it, see friendly_error.
    """
    config = {
        "configurable": {"thread_id": thread_id},
        "recursion_limit": settings.max_model_calls * _STEPS_PER_LOOP + 20,
    }
    turn = Turn(
        principal=principal,
        channel=channel,
        deadline=time.monotonic() + settings.turn_timeout_seconds,
        on_event=on_event,
    )

    def refuse_all(requests: list) -> list:
        return [{"type": "reject", "message": decline_message} for _ in requests]

    def decide(requests: list) -> list:
        # Only the owner can approve anything, however the caller is wired up.
        if on_interrupt is None or principal is not Principal.OWNER:
            return refuse_all(requests)
        asked = time.monotonic()
        try:
            return on_interrupt(requests)
        finally:
            turn.deadline += time.monotonic() - asked  # thinking time is yours, not the agent's

    token = set_turn(turn)
    try:
        # Heal a conversation that was left waiting for an approval nobody gave. Always declined:
        # the person answering now has not seen what that old request was about.
        try:
            stuck = list(getattr(agent.get_state(config), "interrupts", None) or ())
        except Exception:  # no checkpointer / unreadable state: nothing to heal
            stuck = []
        if stuck:
            logger.warning("A conversation was left waiting for an approval; declining it before continuing.")
            _settle(agent, config, {"__interrupt__": stuck}, refuse_all)

        result = agent.invoke({"messages": [{"role": "user", "content": text}]}, config=config)
        result = _settle(agent, config, result, decide, MAX_INTERACTIVE_ROUNDS if on_interrupt else MAX_APPROVAL_ROUNDS)
    finally:
        reset_turn(token)
    reply = _final_reply(result)
    return STOPPED_LOOP if reply.startswith("Model call limits exceeded") else reply
