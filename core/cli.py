"""The command line: chat with Jarvis, see what is configured, manage what it remembers.

    python run_cli.py chat [--thread NAME]
    python run_cli.py status
    python run_cli.py tools [--markdown]
    python run_cli.py memory
    python run_cli.py forget THREAD | --all
    python run_cli.py prune --days 30
"""

import argparse
import sys

CHAT_HELP = """  /help            this list
  /status          what is configured
  /tools           every tool and its permissions
  /new             start a fresh conversation
  /forget          delete this conversation
  /quit            leave"""


def _yes(question: str) -> bool:
    try:
        return input(f"{question} [y/N] ").strip().lower() in {"y", "yes"}
    except EOFError:
        return False


# -- status ------------------------------------------------------------------------------------


def status_lines() -> list[str]:
    from config import DATA_DIR, settings
    from core.cost_tracker import spent_today
    from core.policy import POLICIES
    from core.providers import primary_model_name

    def mark(ok: bool) -> str:
        return "on " if ok else "off"

    lines = ["Brain"]
    try:
        lines.append(f"  model       {primary_model_name()}")
    except ValueError as exc:
        lines.append(f"  model       PROBLEM: {exc}")
    lines.append(f"  fallbacks   {', '.join(settings.fallback_providers) or 'none'}")
    lines.append(f"  spend       about ${spent_today():.2f} of ${settings.daily_cost_cap_usd:.2f} today")

    lines += ["", "Capabilities (according to .env)"]
    groups: dict[str, list] = {}
    for policy in POLICIES.values():
        groups.setdefault(policy.group, []).append(policy)
    for group, policies in groups.items():
        ready = [p for p in policies if not settings.missing(*p.requires)]
        needs = sorted({m.upper() for p in policies for m in settings.missing(*p.requires)})
        note = f"  needs {', '.join(needs)}" if needs else ""
        lines.append(f"  {mark(bool(ready))} {group:<11} {len(ready)}/{len(policies)} tools{note}")
    voice = settings.missing("deepgram_api_key", "elevenlabs_api_key", "jarvis_pin")
    lines.append(f"  {mark(not voice)} {'Voice loop':<11}" + (f" needs {', '.join(v.upper() for v in voice)}" if voice else " ready"))
    lines.append(f"  {mark(settings.whatsapp_enabled)} WhatsApp server (experimental, unofficial)")

    lines += ["", "Limits"]
    lines.append(f"  per message {settings.max_model_calls} model calls, {settings.max_tool_calls} tool calls, {settings.turn_timeout_seconds}s")
    lines.append(f"  file tools  {', '.join(str(r) for r in settings.file_roots)}")
    lines.append(f"  data        {DATA_DIR}")
    lines.append(f"  tracing     {'ON: conversations are uploaded to LangSmith' if settings.langchain_tracing_v2 and settings.langsmith_api_key else 'off'}")

    warnings = config_warnings()
    if warnings:
        lines += ["", "Check these"] + [f"  ! {w}" for w in warnings]
    return lines


def config_warnings() -> list[str]:
    from config import settings

    found = []
    if settings.jarvis_pin and len(settings.jarvis_pin) < 4:
        found.append("JARVIS_PIN is shorter than 4 characters.")
    if settings.whatsapp_enabled:
        if not settings.webhook_secret or len(settings.webhook_secret) < 32:
            found.append("WEBHOOK_SECRET should be at least 32 random characters (openssl rand -hex 32).")
        if not settings.owner_ids:
            found.append("JARVIS_OWNER_NUMBER is not set, so WhatsApp treats nobody as you.")
        if settings.whatsapp_reply_policy == "everyone":
            found.append("WHATSAPP_REPLY_POLICY=everyone: anyone who messages you gets an automatic reply, at your cost.")
    if settings.server_host not in {"127.0.0.1", "localhost", "::1"}:
        found.append(f"SERVER_HOST={settings.server_host} makes the webhook reachable from other devices.")
    if settings.daily_cost_cap_usd == 0:
        found.append("DAILY_COST_CAP_USD is 0, so every request is refused.")
    return found


# -- tools -------------------------------------------------------------------------------------


def tool_rows() -> list[tuple[str, str, str, str, str]]:
    from core.policy import POLICIES

    rows = []
    for name, p in POLICIES.items():
        if p.confirm:
            approval = "always"
        elif p.confirm_after:
            approval = "after " + " + ".join(p.confirm_after) + " data"
        else:
            approval = "no"
        who = "owner, contacts" if p.contact_ok else "owner, at the computer" if p.local_only else "owner"
        rows.append((p.group, name, p.effect, approval, who))
    return rows


def tools_markdown() -> str:
    from core.policy import POLICIES

    rows = tool_rows()
    lines = [
        "# Tool inventory",
        "",
        "Generated from `core/policy.py` with `python run_cli.py tools --markdown`. A test fails if this file is out of date.",
        "",
        f"{len(rows)} tools. *Approval* is whether a person must confirm the call. *Who* is whose messages can trigger it.",
        "",
        "| Group | Tool | What it can do | Approval | Who | Needs in `.env` |",
        "|---|---|---|---|---|---|",
    ]
    for group, name, effect, approval, who in rows:
        needs = ", ".join(f"`{r.upper()}`" for r in POLICIES[name].requires) or "nothing"
        lines.append(f"| {group} | `{name}` | {effect} | {approval} | {who} | {needs} |")
    return "\n".join(lines) + "\n"


def tools_text() -> str:
    from config import settings
    from core.policy import POLICIES

    lines = [f"{'TOOL':<26}{'READY':<7}{'APPROVAL':<33}WHO"]
    for _, name, _, approval, who in tool_rows():
        ready = "no" if settings.missing(*POLICIES[name].requires) else "yes"
        lines.append(f"{name:<26}{ready:<7}{approval:<33}{who}")
    return "\n".join(lines)


# -- chat --------------------------------------------------------------------------------------


def print_event(event) -> None:
    if event.status == "start":
        print(f"  [{event.tool}] running...", flush=True)
    else:
        print(f"  [{event.tool}] {event.status} ({event.seconds:.1f}s)", flush=True)


def chat(thread: str, agent=None) -> int:
    from datetime import datetime

    from core.agent import _ask_in_terminal
    from core.runner import ask_jarvis, friendly_error
    from core.sessions import delete_conversation
    from core.turn import Channel, Principal

    if agent is None:
        from core.agent import get_agent

        agent = get_agent()
    print("Jarvis is ready. /help lists commands, /quit leaves.\n")
    while True:
        try:
            text = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        command = text.lower()
        if not text:
            continue
        if command in {"/quit", "/exit", "quit", "exit"}:
            return 0
        if command == "/help":
            print(CHAT_HELP)
        elif command == "/status":
            print("\n".join(status_lines()))
        elif command == "/tools":
            print(tools_text())
        elif command == "/new":
            thread = f"terminal-{datetime.now():%Y%m%d-%H%M%S}"
            print("Started a new conversation.")
        elif command == "/forget":
            if _yes("Delete this conversation for good?"):
                delete_conversation(thread)
                print("Deleted.")
        elif command.startswith("/"):
            print("Unknown command. /help lists them.")
        else:
            try:
                reply = ask_jarvis(
                    agent, text, thread, principal=Principal.OWNER, channel=Channel.TERMINAL,
                    on_interrupt=_ask_in_terminal, on_event=print_event,
                )
            except KeyboardInterrupt:
                print("\nStopped.")
                continue
            except Exception as exc:  # noqa: BLE001 - keep the chat alive
                import logging

                logging.getLogger(__name__).error("Turn failed: %s: %s", type(exc).__name__, exc)
                reply = friendly_error(exc)
            print(f"Jarvis: {reply or '(no reply)'}\n")


# -- entry -------------------------------------------------------------------------------------


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="run_cli.py", description="Jarvis, an experimental personal AI agent.")
    commands = parser.add_subparsers(dest="command")
    chat_parser = commands.add_parser("chat", help="talk to Jarvis in this terminal (default)")
    chat_parser.add_argument("--thread", default="terminal-test", help="conversation name")
    commands.add_parser("status", help="show what is configured, without revealing keys")
    tools_parser = commands.add_parser("tools", help="list every tool and its permissions")
    tools_parser.add_argument("--markdown", action="store_true", help="print docs/TOOLS.md")
    commands.add_parser("memory", help="list saved conversations")
    forget_parser = commands.add_parser("forget", help="delete a saved conversation")
    forget_parser.add_argument("thread", nargs="?")
    forget_parser.add_argument("--all", action="store_true")
    prune_parser = commands.add_parser("prune", help="delete conversations that have been idle for a while")
    prune_parser.add_argument("--days", type=int, required=True)
    args = parser.parse_args(argv)

    try:
        import config  # noqa: F401
    except Exception as exc:  # noqa: BLE001 - pydantic's message names the setting and hides its value
        print(f"Configuration problem:\n{exc}", file=sys.stderr)
        return 2

    from core.logs import setup_logging

    setup_logging()
    if args.command in (None, "chat"):
        return chat(getattr(args, "thread", "terminal-test"))
    if args.command == "status":
        print("\n".join(status_lines()))
    elif args.command == "tools":
        print(tools_markdown() if args.markdown else tools_text(), end="" if args.markdown else "\n")
    else:
        return _manage_memory(args, forget_parser)
    return 0


def _manage_memory(args, forget_parser) -> int:
    from core import sessions

    if args.command == "memory":
        conversations = sessions.list_conversations()
        for thread_id, when in conversations:
            print(f"{when[:16].replace('T', ' ') or 'unknown':<18}{thread_id}")
        print(f"{len(conversations)} saved conversation(s).")
    elif args.command == "forget":
        if bool(args.thread) == args.all:
            forget_parser.error("name one conversation, or use --all")
        known = [tid for tid, _ in sessions.list_conversations()]
        targets = known if args.all else [args.thread]
        if not args.all and args.thread not in known:
            print("No such conversation. `memory` lists them.")
            return 1
        if not targets or not _yes(f"Delete {len(targets)} conversation(s) for good?"):
            print("Nothing deleted.")
            return 0
        for thread_id in targets:
            sessions.delete_conversation(thread_id)
        print(f"Deleted {len(targets)}.")
    elif args.command == "prune":
        if args.days < 1:
            print("--days must be at least 1.")
            return 1
        if not _yes(f"Delete every conversation idle for {args.days} day(s) or more?"):
            print("Nothing deleted.")
            return 0
        print(f"Deleted {len(sessions.prune_conversations(args.days))}.")
    return 0
