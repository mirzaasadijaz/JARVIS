"""The middleware stack around the agent: permissions, limits, retries, cost and privacy.

Order matters. The first entry is the outermost wrapper around model and tool calls:

    PolicyMiddleware        permissions, deadlines, budget, tool errors, untrusted-content marking
    SummarizationMiddleware keeps long conversations inside the context window
    PIIMiddleware           redacts email addresses (only if enabled)
    HumanInTheLoop          pauses for approval of sensitive tools
    Model/ToolCallLimit     hard caps per message
    ToolRetry               repeats read-only tools after network errors
    ModelFallback           other providers, if you opted in
    ModelRetry              repeats a model call after a transient error
    CostMiddleware          records what each model call cost
"""

import contextvars
import json
import logging
import threading
import time
from typing import Annotated, Any, NotRequired, Optional

import requests
from langchain.agents.middleware import (
    AgentMiddleware,
    AgentState,
    HumanInTheLoopMiddleware,
    ModelCallLimitMiddleware,
    ModelFallbackMiddleware,
    ModelRetryMiddleware,
    PIIMiddleware,
    SummarizationMiddleware,
    ToolCallLimitMiddleware,
    ToolRetryMiddleware,
)
from langchain.agents.middleware.types import PrivateStateAttr
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import SystemMessage, ToolMessage
from langgraph.errors import GraphBubbleUp

from config import settings
from core import cost_tracker
from core.policy import POLICIES, ToolPolicy, denial_reason
from core.prompts import system_prompt
from core.redaction import redact_secrets
from core.turn import ToolEvent, TurnTimeout, current_turn
from core.untrusted import wrap_untrusted

audit = logging.getLogger("jarvis.audit")

MAX_IDENTICAL_CALLS = 3
MAX_ARGUMENT_CHARS = 200_000

# Kept for readers of the old name: every tool that always needs approval.
SENSITIVE_TOOLS = {name: True for name, policy in POLICIES.items() if policy.confirm}


class PolicyState(AgentState):
    # Kinds of data this conversation has been exposed to: "private", "untrusted".
    # Kept in the saved state so summarizing old messages does not forget it.
    jarvis_exposure: NotRequired[Annotated[list[str], PrivateStateAttr]]


def _call_with_timeout(fn, seconds: float):
    """Runs fn in a daemon thread. A thread cannot be killed, so on timeout the work may still finish."""
    box: dict[str, Any] = {}
    context = contextvars.copy_context()

    def work():
        try:
            box["value"] = context.run(fn)
        except BaseException as exc:  # noqa: BLE001 - re-raised in the caller's thread
            box["error"] = exc

    thread = threading.Thread(target=work, name="jarvis-tool", daemon=True)
    thread.start()
    thread.join(seconds)
    if thread.is_alive():
        raise TimeoutError
    if "error" in box:
        raise box["error"]
    return box["value"]


class PolicyMiddleware(AgentMiddleware):
    """Enforces core/policy.py. Every tool call passes through here, whatever the model asked for."""

    state_schema = PolicyState

    def __init__(self, policies: Optional[dict[str, ToolPolicy]] = None):
        super().__init__()
        self.policies = POLICIES if policies is None else policies

    # -- model calls -------------------------------------------------------------------------

    def before_model(self, state, runtime):
        exposure = set(state.get("jarvis_exposure") or [])
        before = len(exposure)
        for message in state["messages"]:
            if message.type == "tool" and getattr(message, "status", "success") != "error":
                policy = self.policies.get(message.name or "")
                if policy and policy.private:
                    exposure.add("private")
                if policy and policy.untrusted:
                    exposure.add("untrusted")
        return {"jarvis_exposure": sorted(exposure)} if len(exposure) != before else None

    def wrap_model_call(self, request, handler):
        turn = current_turn()
        if turn.remaining() <= 0:
            raise TurnTimeout("This request took too long and was stopped.")
        cost_tracker.check_within_budget()
        # Least privilege starts here: the model only sees tools this person can use right now.
        tools = [t for t in request.tools if denial_reason(getattr(t, "name", ""), turn, self.policies) is None]
        return handler(request.override(tools=tools, system_message=SystemMessage(system_prompt(turn))))

    # -- tool calls --------------------------------------------------------------------------

    def wrap_tool_call(self, request, handler):
        turn = current_turn()
        call = request.tool_call
        name, args = call["name"], call.get("args") or {}
        policy = self.policies.get(name)

        reason = denial_reason(name, turn, self.policies) or self._limit_reason(turn, name, args)
        if reason:
            return self._refuse(call, turn, reason, "denied")

        turn.emit(ToolEvent(name, "start"))
        started = time.monotonic()
        try:
            result = _call_with_timeout(lambda: handler(request), min(policy.timeout, max(turn.remaining(), 0.1)))
        except GraphBubbleUp:
            raise  # LangGraph's own control flow, not a failure
        except TimeoutError:
            text = f"{name} did not finish in time and was abandoned."
            if policy.confirm:
                text += " It may still have taken effect. Do not repeat it; ask the user to check."
            return self._refuse(call, turn, text, "timeout", started)
        except Exception as exc:  # noqa: BLE001 - the model gets a readable error and can carry on
            detail = redact_secrets(" ".join(str(exc).split()))[:300]
            return self._refuse(call, turn, f"{name} failed: {type(exc).__name__}: {detail}", "error", started)

        failed = isinstance(result, ToolMessage) and result.status == "error"
        self._log(turn, name, args, "error" if failed else "ok", started)
        return self._tidy(result, name, policy)

    def _limit_reason(self, turn, name, args) -> Optional[str]:
        if turn.remaining() <= 0:
            return "The time limit for this request has been reached. Answer with what you have."
        fingerprint = json.dumps(args, sort_keys=True, default=str)
        if len(fingerprint) > MAX_ARGUMENT_CHARS:
            return f"The arguments for {name} are too large."
        if args:  # argument-less tools (read the page, take a screenshot) are repeated legitimately
            key = (name, fingerprint)
            turn.repeats[key] = turn.repeats.get(key, 0) + 1
            if turn.repeats[key] > MAX_IDENTICAL_CALLS:
                return f"{name} was already called {MAX_IDENTICAL_CALLS} times with the same arguments. Try something else or answer now."
        return None

    def _refuse(self, call, turn, text, status, started=None) -> ToolMessage:
        self._log(turn, call["name"], call.get("args") or {}, status, started)
        return ToolMessage(content=text, name=call["name"], tool_call_id=call["id"], status="error")

    @staticmethod
    def _log(turn, name, args, status, started=None) -> None:
        seconds = time.monotonic() - started if started is not None else 0.0
        turn.emit(ToolEvent(name, status, seconds))
        # Argument names only: the values can be messages, addresses or file contents.
        audit.info(
            "tool=%s status=%s seconds=%.2f by=%s via=%s args=%s",
            name, status, seconds, turn.principal.value, turn.channel.value, sorted(args),
        )

    @staticmethod
    def _tidy(result, name, policy):
        """Strips secrets, caps the size and marks outside content. Image results pass through."""
        if not isinstance(result, ToolMessage) or not isinstance(result.content, str):
            return result
        text = redact_secrets(result.content)
        limit = settings.max_tool_output_chars
        if len(text) > limit:
            text = f"{text[:limit]}\n[cut: {len(text) - limit} more characters not shown]"
        if policy.untrusted and result.status != "error":
            text = wrap_untrusted(text, name)
        return result.model_copy(update={"content": text})


class CostMiddleware(AgentMiddleware):
    """Records the price of every model call. Innermost, so retries and fallbacks are counted."""

    def wrap_model_call(self, request, handler):
        response = handler(request)
        for message in response.result:
            usage = getattr(message, "usage_metadata", None)
            if usage:
                cost_tracker.record_usage(_model_name(request.model), usage.get("input_tokens", 0), usage.get("output_tokens", 0))
        return response


class _SummaryCost(BaseCallbackHandler):
    """Summaries call the model directly, past CostMiddleware, so their price is recorded here."""

    def __init__(self, model_name: str):
        self.model_name = model_name

    def on_llm_end(self, response, **kwargs):
        for generations in response.generations:
            for generation in generations:
                usage = getattr(getattr(generation, "message", None), "usage_metadata", None)
                if usage:
                    cost_tracker.record_usage(self.model_name, usage.get("input_tokens", 0), usage.get("output_tokens", 0))


def _summary_model(model):
    if not isinstance(model, BaseChatModel):
        return model
    return model.model_copy(update={"callbacks": [_SummaryCost(_model_name(model))]})


def _model_name(model) -> str:
    return str(getattr(model, "model", None) or getattr(model, "model_name", None) or "unknown")


def is_transient(exc: Exception) -> bool:
    """Network trouble and overloaded servers are worth one more try. Bad input is not."""
    if isinstance(exc, (requests.ConnectionError, requests.Timeout)):
        return True
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        return exc.response.status_code == 429 or exc.response.status_code >= 500
    return type(exc).__name__ in {"GeocoderTimedOut", "GeocoderUnavailable", "GeocoderServiceError"}


def _approval_config(policies: dict[str, ToolPolicy]) -> dict:
    # Approve or reject only: "edit" would let a reviewer's typo run something nobody asked for.
    decisions = ["approve", "reject"]
    config = {}
    for name, policy in policies.items():
        if policy.confirm:
            config[name] = {"allowed_decisions": decisions}
        elif policy.confirm_after:
            needed = set(policy.confirm_after)
            config[name] = {
                "allowed_decisions": decisions,
                "when": lambda request, needed=needed: needed <= set(request.state.get("jarvis_exposure") or []),
            }
    return config


def build_middleware(model, *, fallbacks: tuple = (), policies: Optional[dict[str, ToolPolicy]] = None) -> list:
    """model: the chat model (or "provider:name" string) your agent uses; it also writes the summaries."""
    policies = POLICIES if policies is None else policies
    stack: list = [
        PolicyMiddleware(policies),
        SummarizationMiddleware(model=_summary_model(model), trigger=("tokens", settings.context_trigger_tokens), keep=("messages", 20)),
    ]
    if settings.should_redact_emails:
        stack.append(PIIMiddleware("email", strategy="redact", apply_to_input=True))
    stack += [
        HumanInTheLoopMiddleware(interrupt_on=_approval_config(policies)),
        # Per message, not per saved conversation: a thread_limit would refuse every tool
        # for good once a long-lived WhatsApp or voice thread reached it.
        ModelCallLimitMiddleware(run_limit=settings.max_model_calls, exit_behavior="end"),
        ToolCallLimitMiddleware(run_limit=settings.max_tool_calls, exit_behavior="continue"),
        # Only read-only tools: repeating a send or a post could do it twice.
        ToolRetryMiddleware(
            max_retries=2,
            tools=[name for name, policy in policies.items() if policy.retry],
            retry_on=is_transient,
            on_failure="error",
            initial_delay=0.5,
            max_delay=4.0,
        ),
    ]
    if fallbacks:
        stack.append(ModelFallbackMiddleware(*fallbacks))
    stack += [
        # "error": the default would hand the provider's raw error text to the user as a reply.
        ModelRetryMiddleware(max_retries=2, on_failure="error", initial_delay=1.0, max_delay=8.0),
        CostMiddleware(),
    ]
    return stack
