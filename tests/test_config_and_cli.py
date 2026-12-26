"""Configuration checks, redaction, WhatsApp access rules and the command line."""

import builtins
import logging

import pytest
from langchain_core.messages import AIMessage
from pydantic import ValidationError

from config import Settings, settings
from conftest import LID, PHONE, ROOT, STRANGER, ScriptedModel, Stubs, signed_post
from core import cli, sessions
from core.redaction import RedactingFilter, redact_for_log, redact_secrets
from whatsapp_server.access import Access, access_for

BASE = {"_env_file": None, "google_api_key": "AIza-not-real-key"}


# -- settings ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [{"timezone": "Mars/Base"}, {"log_level": "loud"}, {"server_port": 0}, {"whatsapp_bridge_url": "localhost"},
     {"max_model_calls": 0}, {"whatsapp_reply_policy": "friends"}, {"jarvis_fallback_providers": "groq,acme"}, {"meta_graph_version": "26"}],
)  # fmt: skip
def test_bad_values_are_refused_without_printing_keys(bad):
    with pytest.raises(ValidationError) as caught:
        Settings(**BASE, **bad)
    assert "AIza" not in str(caught.value)


def test_a_brain_key_is_required(monkeypatch):
    monkeypatch.delenv("GOOGLE_API_KEY")
    with pytest.raises(ValidationError, match="No brain configured"):
        Settings(_env_file=None)


def test_safe_defaults(monkeypatch):
    for name in ("WHATSAPP_ENABLED", "JARVIS_OWNER_NUMBER"):
        monkeypatch.delenv(name)
    fresh = Settings(**BASE)
    assert not fresh.whatsapp_enabled and not fresh.langchain_tracing_v2 and fresh.server_host == "127.0.0.1"
    assert fresh.whatsapp_reply_policy == "allowlist" and fresh.fallback_providers == []


def test_blank_lines_in_env_mean_not_set(tmp_path, monkeypatch):
    monkeypatch.delenv("WHATSAPP_ENABLED")
    (tmp_path / ".env").write_text("GOOGLE_API_KEY=abc\nWHATSAPP_ENABLED=\nREDACT_EMAILS=\nSERVER_PORT=\n")
    loaded = Settings(_env_file=tmp_path / ".env")
    assert loaded.whatsapp_enabled is False and loaded.redact_emails is None and loaded.server_port == 8000


def test_env_example_lists_every_setting_and_nothing_else():
    keys = {line.split("=")[0].lstrip("# ").lower() for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines() if "=" in line and line.split("=")[0].lstrip("# ").replace("_", "").isalnum() and line.split("=")[0].lstrip("# ").isupper()}
    assert keys == set(Settings.model_fields)


def test_repr_hides_secrets():
    assert "AIza" not in repr(Settings(**BASE)) and "***" in repr(Settings(**BASE))


# -- redaction ----------------------------------------------------------------------------------------------


def test_redaction():
    text = "GET https://x.example/?q=1&appid=abc123 Bearer abcdefghijk test-key-not-real 923001234567@c.us asad@mail.example"
    clean = redact_for_log(text)
    for secret in ("abc123", "abcdefghijk", "test-key-not-real", "92300123", "asad@"):
        assert secret not in clean
    assert "***4567@c.us" in clean and "q=1" in clean
    assert redact_secrets("call 923001234567") == "call 923001234567", "tool results keep phone numbers"


def test_log_filter_covers_arguments_and_tracebacks():
    try:
        raise RuntimeError("failed with key=supersecret")
    except RuntimeError:
        import sys

        record = logging.LogRecord("x", logging.ERROR, "f", 1, "to %s", ("923001234567",), sys.exc_info())
    RedactingFilter().filter(record)
    out = logging.Formatter().format(record)
    assert "supersecret" not in out and "92300" not in out and "RuntimeError" in out


# -- WhatsApp access --------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sender, expected",
    [(LID, Access.OWNER), (PHONE, Access.OWNER), (STRANGER, Access.NONE), ("923001234567@lid", Access.NONE),
     ("22952607240241@c.us", Access.NONE), ("923001234567@g.us", Access.NONE), ("923001234567@c.us@lid", Access.NONE), ("", Access.NONE)],
)  # fmt: skip
def test_who_is_who(sender, expected):
    assert access_for(sender) is expected


def test_allow_list_and_everyone(monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_allowed_senders", "+44 7700 900123")
    assert access_for(STRANGER) is Access.CONTACT and access_for("15550001111@c.us") is Access.NONE
    monkeypatch.setattr(settings, "whatsapp_reply_policy", "everyone")
    assert access_for("15550001111@c.us") is Access.CONTACT


class Recorder:
    def __init__(self):
        self.principals = []

    def invoke(self, payload, config=None):
        from core.turn import current_turn

        self.principals.append(current_turn().principal.value)
        return {"messages": [AIMessage("hello")]}

    def get_state(self, config):
        raise RuntimeError


def message(sender, **over):
    return {"sender": sender, "from_me": False, "type": "text", "text": "hi", **over}


def test_strangers_get_no_reply(webhook_client, bridge):
    agent = Stubs.agent = Recorder()
    assert signed_post(webhook_client, message(STRANGER)).json() == {"status": "ignored"}
    assert agent.principals == [] and bridge.requests == []


def test_contacts_and_owner_get_their_own_permissions(webhook_client, bridge, monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_reply_policy", "everyone")
    agent = Stubs.agent = Recorder()
    signed_post(webhook_client, message(STRANGER))
    signed_post(webhook_client, message(LID))
    assert agent.principals == ["contact", "owner"]
    assert bridge.texts() == ["Hi! I'm Asad's bot.\n\nhello", "hello"], "the introduction is for contacts"


def test_files_from_contacts_are_not_indexed(webhook_client, bridge, monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_reply_policy", "everyone")
    Stubs.ingest = staticmethod(lambda *a, **k: pytest.fail("must not be indexed"))
    signed_post(webhook_client, message(STRANGER, type="document", media_base64="YWJj", filename="a.txt"))
    assert "can't take files" in bridge.texts()[0]


def test_flooding_is_ignored(webhook_client, bridge):
    Stubs.agent = Recorder()
    statuses = [signed_post(webhook_client, message(LID)).json()["status"] for _ in range(12)]
    assert statuses == ["ok"] * 10 + ["ignored"] * 2


def test_forget_command_deletes_only_that_conversation(webhook_client, bridge, monkeypatch):
    deleted = []
    monkeypatch.setattr("whatsapp_server.webhook.delete_conversation", deleted.append)
    agent = Stubs.agent = Recorder()
    signed_post(webhook_client, message(LID, text=" /Forget "))
    assert deleted == [f"whatsapp-{LID}"] and agent.principals == [] and "deleted our conversation" in bridge.texts()[0]


def test_disabled_means_disabled(webhook_client, monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_enabled", False)
    assert signed_post(webhook_client, message(LID)).status_code == 503


def test_oversized_requests_are_refused(webhook_client, monkeypatch):
    monkeypatch.setattr("whatsapp_server.security.MAX_BODY_BYTES", 100)
    assert signed_post(webhook_client, message(LID, text="x" * 200)).status_code == 413


def test_sends_are_signed(webhook_client, bridge):
    Stubs.agent = Recorder()
    signed_post(webhook_client, message(LID))
    assert bridge.signatures_ok == [True]


def test_logs_do_not_show_phone_numbers(webhook_client, bridge, caplog):
    with caplog.at_level("INFO"):
        signed_post(webhook_client, message(STRANGER))
    assert "***0123@c.us" in caplog.text and "447700900123" not in caplog.text


# -- command line -------------------------------------------------------------------------------------------------


def answer(monkeypatch, *lines):
    replies = iter(lines)

    def fake_input(prompt=""):
        try:
            return next(replies)
        except StopIteration:
            raise EOFError from None

    monkeypatch.setattr(builtins, "input", fake_input)


def test_status_shows_setup_but_no_secret(capsys, monkeypatch):
    monkeypatch.setattr(settings, "jarvis_pin", "12")
    assert cli.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "google_genai:gemini-3.8-flash" in out and "VOYAGE_API_KEY" in out and "JARVIS_PIN is shorter" in out
    assert "test-key-not-real" not in out and "test-secret" not in out


def test_tools_command(capsys):
    cli.main(["tools"])
    assert "send_email" in capsys.readouterr().out


@pytest.mark.parametrize("reply, left", [("n", 1), ("y", 0)])
def test_forget_asks_first(monkeypatch, capsys, tmp_path, reply, left):
    from test_memory import talk

    monkeypatch.setattr(sessions, "DB_PATH", tmp_path / "jarvis.db")
    talk("demo")
    answer(monkeypatch, reply)
    cli.main(["forget", "demo"])
    assert len(sessions.list_conversations()) == left


def test_forget_needs_exactly_one_target():
    for wrong in (["forget"], ["forget", "a", "--all"]):
        with pytest.raises(SystemExit):
            cli.main(wrong)


def real_agent_module():
    """conftest replaces core.agent; the chat needs the real approval prompt."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("agent_under_test", ROOT / "core" / "agent.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_chat_end_to_end(monkeypatch, capsys, tmp_path):
    """A whole terminal session: a status line per tool, an approval, an outage, a clean exit."""
    import sqlite3
    import sys

    from langgraph.checkpoint.sqlite import SqliteSaver

    from core.factory import build_agent
    from tools.coding import write_file

    monkeypatch.setitem(sys.modules, "core.agent", real_agent_module())
    monkeypatch.setattr(settings, "jarvis_file_roots", str(tmp_path))
    monkeypatch.setattr("time.sleep", lambda s: None)
    call = AIMessage("", tool_calls=[{"name": "write_file", "args": {"path": "a.txt", "content": "hi\x1b[2K"}, "id": "1"}])
    model = ScriptedModel(script=[call, AIMessage("Saved."), *[RuntimeError("secret internals")] * 3], seen=[])
    agent = build_agent(model=model, tools=[write_file], checkpointer=SqliteSaver(sqlite3.connect(":memory:", check_same_thread=False)))
    answer(monkeypatch, "/help", "/bogus", "save it", "y", "again", "/quit")
    assert cli.chat("t", agent=agent) == 0
    out = capsys.readouterr().out
    assert "[write_file] ok" in out and "Jarvis: Saved." in out and "Unknown command" in out
    assert r"\x1b[2K" in out and "\x1b" not in out, "control characters in arguments are shown, not executed"
    assert "went wrong" in out and "secret internals" not in out
    assert (tmp_path / "a.txt").exists()


def test_popup_without_a_display_declines(monkeypatch):
    import sys

    from core.approval import ask_in_popup

    monkeypatch.setitem(sys.modules, "tkinter", None)
    assert ask_in_popup([{"name": "send_email", "args": {}}])[0]["type"] == "reject"


def test_voice_loop_wires_approval_to_the_popup():
    source = (ROOT / "voice" / "loop.py").read_text(encoding="utf-8")
    assert "on_interrupt=ask_in_popup" in source and "principal=Principal.OWNER" in source


def test_uvicorn_access_lines_still_format_and_are_redacted():
    from uvicorn.logging import AccessFormatter

    args = ("127.0.0.1:5000", "GET", "/webhook?token=sk-ant-api03-" + "a" * 40, "1.1", 200)
    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d', args, None)
    assert RedactingFilter().filter(record)
    line = AccessFormatter('%(client_addr)s "%(request_line)s" %(status_code)s', use_colors=False).format(record)
    assert "200" in line and "/webhook" in line and "aaaa" not in line
