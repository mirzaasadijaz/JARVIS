"""@tool read_file, write_file, apply_patch: text files inside the folders you allow.

Paths are checked by core/safe_paths.py (JARVIS_FILE_ROOTS, default data/workspace).
Writing always needs approval, see core/policy.py.
"""

import os
import tempfile
from pathlib import Path

from langchain_core.tools import tool

from core.safe_paths import MAX_READ_BYTES, MAX_WRITE_CHARS, check_size, resolve_allowed


def _replace_contents(path: Path, content: str) -> None:
    """Writes to a temporary file first, so a crash can't leave a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".jarvis-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        os.chmod(tmp, path.stat().st_mode & 0o777 if path.exists() else 0o600)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def _read(path: Path) -> str:
    check_size(path, MAX_READ_BYTES)
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


@tool
def read_file(path: str) -> str:
    """Read and return the contents of a text file in an allowed folder."""
    try:
        return _read(resolve_allowed(path))
    except UnicodeDecodeError:
        return f"Error: {path} is not a text file."
    except (ValueError, OSError) as exc:
        return f"Error: {exc}"


@tool
def write_file(path: str, content: str) -> str:
    """Write content to a file in an allowed folder, creating parent folders if needed.
    Overwrites the file if it already exists."""
    if len(content) > MAX_WRITE_CHARS:
        return f"Error: that is too much text for one file (limit {MAX_WRITE_CHARS} characters)."
    try:
        target = resolve_allowed(path)
        _replace_contents(target, content)
    except (ValueError, OSError) as exc:
        return f"Error: {exc}"
    return f"Wrote {len(content)} characters to {target}"


@tool
def apply_patch(path: str, old_text: str, new_text: str) -> str:
    """Replace one exact occurrence of old_text with new_text in a file.
    Fails if old_text doesn't appear exactly once, so a bad match can't
    silently corrupt the file.

    Args:
        path: File to edit
        old_text: Exact text to find (must appear exactly once)
        new_text: Text to replace it with
    """
    if not old_text:
        return "Error: old_text must not be empty."
    try:
        target = resolve_allowed(path)
        content = _read(target)
        count = content.count(old_text)
        if count == 0:
            return f"Error: text not found in {path}"
        if count > 1:
            return f"Error: text appears {count} times in {path}, it must be unique"
        _replace_contents(target, content.replace(old_text, new_text))
    except UnicodeDecodeError:
        return f"Error: {path} is not a text file."
    except (ValueError, OSError) as exc:
        return f"Error: {exc}"
    return f"Patched {target}"
