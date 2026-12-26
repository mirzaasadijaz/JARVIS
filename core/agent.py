"""The shared agent instance, and the terminal chat.

`from core.agent import agent` builds the agent on first use, so importing this
module has no side effects. How it is built: core/factory.py. What it may do:
core/policy.py.
"""

import sys
import threading
from pathlib import Path

# Only matters if this file is run directly (`python core/agent.py`)
# rather than via run_cli.py, run_voice.py or run_server.py.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

_agent = None
_build_lock = threading.Lock()


def get_agent():
    global _agent
    with _build_lock:
        if _agent is None:
            from core.factory import build_agent

            _agent = build_agent()
            _start_scheduler()
        return _agent


def _start_scheduler() -> None:
    """Alarms and reminders need the scheduler running."""
    try:
        from tools.scheduling import scheduler
    except Exception:  # noqa: BLE001 - load_tools already reported why
        return
    if not scheduler.running:
        scheduler.start()


def __getattr__(name: str):
    if name == "agent":
        return get_agent()
    raise AttributeError(name)


def _ask_in_terminal(action_requests: list) -> list:
    """Terminal only: answers human-in-the-loop approval requests by asking you.
    Anything but y / yes declines. Arguments are printed in full, with control
    characters escaped, so what you approve is exactly what runs."""
    decisions = []
    for request in action_requests:
        print(f"\n  Jarvis wants to run {request['name']} with:")
        for key, value in request["args"].items():
            print(f"    {key} = {value!r}")
        approved = input("  Approve? [y/N] ").strip().lower() in {"y", "yes"}
        decisions.append({"type": "approve"} if approved else {"type": "reject", "message": "The user declined."})
    return decisions


if __name__ == "__main__":
    from core.cli import main

    sys.exit(main(["chat"]))
