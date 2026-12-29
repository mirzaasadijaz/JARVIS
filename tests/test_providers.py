"""LLM provider choice, outages, fallbacks and the spend cap. No real provider is contacted."""

import sqlite3

import pytest
from langchain_core.messages import AIMessage
from langgraph.checkpoint.sqlite import SqliteSaver

from config import settings
from conftest import ScriptedModel
from core import cost_tracker, providers
from core.factory import build_agent, load_tools
from core.middleware import build_middleware
from core.runner import GENERIC_ERROR, ask_jarvis, friendly_error


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda seconds: None)


def agent_for(model, fallbacks=()):
    from langchain.agents import create_agent

    saver = SqliteSaver(sqlite3.connect(":memory:", check_same_thread=False))
    return create_agent(model=model, tools=[], middleware=build_middleware(model, fallbacks=fallbacks), checkpointer=saver)


def scripted(*script):
    return ScriptedModel(script=list(script), seen=[])


class Overloaded(Exception):
    status_code = 529


def test_a_short_outage_is_retried():
    model = scripted(Overloaded("busy"), Overloaded("busy"), AIMessage("back"))
    assert ask_jarvis(agent_for(model), "hi", "t") == "back" and len(model.seen) == 3


def test_a_long_outage_is_raised_after_a_bounded_number_of_tries():
    model = scripted(*[Overloaded("provider internals")] * 10)
    with pytest.raises(Overloaded):
        ask_jarvis(agent_for(model), "hi", "t")
    assert len(model.seen) == 3


def test_fallback_answers_when_the_main_provider_is_down():
    main, backup = scripted(*[Overloaded("x")] * 3), scripted(AIMessage("from backup"))
    assert ask_jarvis(agent_for(main, (backup,)), "hi", "t") == "from backup"


def test_fallbacks_are_opt_in(monkeypatch):
    monkeypatch.setattr(settings, "groq_api_key", "groq-key")
    assert providers.fallback_models("google_genai:x") == ()
    made = []
    monkeypatch.setattr(settings, "jarvis_fallback_providers", "groq,openai,google")
    monkeypatch.setattr(providers, "make_model", lambda name: made.append(name) or name)
    providers.fallback_models("google_genai:x")
    assert made == ["groq:openai/gpt-oss-120b"], "no key for openai, and google is already the main one"


def test_a_fallback_whose_package_is_missing_is_skipped(monkeypatch):
    def broken(name):
        raise ImportError("langchain_groq")

    monkeypatch.setattr(settings, "groq_api_key", "groq-key")
    monkeypatch.setattr(settings, "jarvis_fallback_providers", "groq")
    monkeypatch.setattr(providers, "make_model", broken)
    assert providers.fallback_models("google_genai:x") == ()


def test_model_choice(monkeypatch):
    assert providers.primary_model_name() == "google_genai:gemini-3.8-flash"
    monkeypatch.setattr(settings, "jarvis_model", "google_genai:gemini-3.7-flash")
    assert providers.primary_model_name() == "google_genai:gemini-3.7-flash"
    monkeypatch.setattr(settings, "jarvis_model", "anthropic:claude-sonnet-5")
    with pytest.raises(ValueError, match="anthropic_api_key"):
        providers.primary_model_name()
    monkeypatch.setattr(settings, "jarvis_model", "gpt-5.4")
    with pytest.raises(ValueError, match="provider:model"):
        providers.primary_model_name()


@pytest.mark.parametrize("status, words", [(401, "API key"), (429, "quota"), (500, "went wrong")])
def test_friendly_errors_never_repeat_the_raw_error(status, words):
    exc = RuntimeError("sk-secret internals")
    exc.status_code = status
    assert words in friendly_error(exc) and "internals" not in friendly_error(exc)


def test_unknown_errors_are_generic():
    assert friendly_error(RuntimeError("boom")) == GENERIC_ERROR


# -- spend cap ------------------------------------------------------------------------------------


def priced(text, tokens):
    return AIMessage(text, usage_metadata={"input_tokens": tokens, "output_tokens": 0, "total_tokens": tokens})


def test_spend_is_recorded_and_the_cap_stops_the_next_message(monkeypatch):
    monkeypatch.setattr(settings, "daily_cost_cap_usd", 1.0)
    model = scripted(priced("one", 300_000), AIMessage("two"))  # an unlisted model is priced at $5 per million
    agent = agent_for(model)
    assert ask_jarvis(agent, "hi", "t") == "one"
    assert cost_tracker.spent_today() == pytest.approx(1.5)
    with pytest.raises(cost_tracker.BudgetExceeded) as caught:
        ask_jarvis(agent, "again", "t")
    assert len(model.seen) == 1 and "DAILY_COST_CAP_USD" in friendly_error(caught.value)


def test_rates():
    assert cost_tracker.rate_for("anthropic:claude-sonnet-5") == (2.0, 10.0)
    assert cost_tracker.rate_for("models/gemini-3.8-flash") == (1.5, 7.5)
    assert cost_tracker.rate_for("brand-new-model") == cost_tracker.UNKNOWN_RATE
    assert all(cost_tracker.rate_for(name) != cost_tracker.UNKNOWN_RATE for name in providers.DEFAULT_MODELS.values())


def test_counter_survives_a_damaged_file_and_a_new_day():
    cost_tracker.record_usage("claude-sonnet-5", 1_000_000, 0)
    assert cost_tracker.spent_today() == 2.0
    cost_tracker.STATE_PATH.write_text('{"date": "2020-01-01", "spend_usd": 99}')
    assert cost_tracker.spent_today() == 0
    cost_tracker.STATE_PATH.write_text("{half a fi")
    assert cost_tracker.spent_today() == 0


# -- building the agent ------------------------------------------------------------------------------


def test_a_broken_tool_module_costs_only_its_own_tools(monkeypatch):
    import importlib

    real = importlib.import_module

    def flaky(name, *args):
        if name == "tools.maps":
            raise KeyError("DISPLAY")
        return real(name, *args)

    monkeypatch.setattr("core.factory.TOOL_MODULES", {"tools.maps": ("geocode",), "tools.weather": ("get_weather",)})
    monkeypatch.setattr("core.factory.importlib.import_module", flaky)
    tools, failed = load_tools()
    assert [t.name for t in tools] == ["get_weather"] and "DISPLAY" in failed["tools.maps"]


def test_tracing_is_off_unless_asked_for(monkeypatch):
    import os

    saver = SqliteSaver(sqlite3.connect(":memory:", check_same_thread=False))
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "true")
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    build_agent(model=scripted(), tools=[], checkpointer=saver)
    assert os.environ["LANGSMITH_TRACING"] == os.environ["LANGCHAIN_TRACING_V2"] == "false"


def test_email_redaction_follows_gmail_setup(monkeypatch):
    def has_pii():
        return any("PII" in type(m).__name__ for m in build_middleware(scripted()))

    assert has_pii()
    monkeypatch.setattr(settings, "gmail_refresh_token", "token")
    assert not has_pii(), "send_email needs to see the address"
    monkeypatch.setattr(settings, "redact_emails", True)
    assert has_pii()


def test_summaries_count_towards_the_daily_cost():
    from core import cost_tracker
    from core.middleware import _summary_model

    reply = AIMessage("short", usage_metadata={"input_tokens": 1_000_000, "output_tokens": 0, "total_tokens": 1_000_000})
    original = ScriptedModel(script=[reply])
    _summary_model(original).invoke("summarize this")
    assert cost_tracker.spent_today() == cost_tracker.UNKNOWN_RATE[0]
    assert not original.callbacks, "the agent's own model must not be counted twice"
