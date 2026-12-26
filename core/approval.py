"""Asks the person at the computer to approve a sensitive action. No answer means no."""

import json
import logging

logger = logging.getLogger(__name__)

POPUP_TIMEOUT_SECONDS = 60


def reject(message: str = "The user declined.") -> dict:
    return {"type": "reject", "message": message}


def describe(request: dict) -> str:
    """The exact call, in full. JSON escapes control characters, so arguments can't disguise themselves."""
    return f"{request['name']}\n{json.dumps(request.get('args', {}), indent=2, ensure_ascii=True, default=str)}"


def ask_in_popup(action_requests: list) -> list:
    """Voice mode: shows each action in a window on this computer and waits for a click.

    A spoken "yes" is not accepted, because a recording or anyone nearby could say it.
    """
    return [{"type": "approve"} if _popup(describe(r)) else reject() for r in action_requests]


def _popup(text: str) -> bool:
    try:
        import tkinter as tk

        root = tk.Tk()
    except Exception as exc:  # noqa: BLE001 - no tkinter or no display: nobody can approve
        logger.warning("Could not show the approval window (%s); the action was declined.", type(exc).__name__)
        return False

    answer = {"approved": False}

    def finish(approved: bool) -> None:
        answer["approved"] = approved
        root.destroy()

    root.title("Jarvis needs your approval")
    root.attributes("-topmost", True)
    tk.Label(root, text="Jarvis wants to run:").pack(padx=15, pady=(15, 5), anchor="w")
    box = tk.Text(root, width=70, height=14, wrap="word")
    box.insert("1.0", text)
    box.configure(state="disabled")
    box.pack(padx=15)
    buttons = tk.Frame(root)
    buttons.pack(pady=12)
    deny = tk.Button(buttons, text="Decline", command=lambda: finish(False))
    deny.pack(side="left", padx=8)
    tk.Button(buttons, text="Approve", command=lambda: finish(True)).pack(side="left", padx=8)
    deny.focus_set()
    root.after(POPUP_TIMEOUT_SECONDS * 1000, lambda: finish(False))
    root.mainloop()
    return answer["approved"]
