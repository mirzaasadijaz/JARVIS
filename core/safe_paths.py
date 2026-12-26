"""Confines the file tools to the folders you allow, and keeps them away from credentials."""

import os
from pathlib import Path

from config import DATA_DIR, settings

MAX_READ_BYTES = 1_000_000
MAX_WRITE_CHARS = 500_000
MAX_INGEST_BYTES = 25_000_000

_BLOCKED_PARTS = {".git", ".ssh", ".gnupg", ".aws", ".wwebjs_auth", ".wwebjs_cache", "node_modules"}
_BLOCKED_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".kdbx", ".db", ".db-wal", ".db-shm", ".sqlite", ".sqlite3"}
_BLOCKED_NAMES = {"id_rsa", "id_ed25519", "id_ecdsa", "credentials", "credentials.json", ".netrc", ".npmrc", ".pypirc"}


def resolve_allowed(path: str) -> Path:
    """The real path, or ValueError. Relative paths are taken from the first allowed folder."""
    if not path or "\x00" in path:
        raise ValueError("A file path is required.")
    roots = [root.resolve() for root in settings.file_roots]
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        candidate = roots[0] / candidate
    real = candidate.resolve()  # follows symlinks, so a link can't lead outside
    root = next((r for r in roots if real.is_relative_to(r)), None)
    if root is None:
        raise ValueError(f"'{path}' is outside the folders Jarvis may use ({', '.join(map(str, roots))}). Change JARVIS_FILE_ROOTS to allow more.")

    name = real.name.lower()
    parts = {part.lower() for part in real.parts}
    if (
        parts & _BLOCKED_PARTS
        or name in _BLOCKED_NAMES
        or (name.startswith(".env") and name != ".env.example")
        or any(name.endswith(suffix) for suffix in _BLOCKED_SUFFIXES)
    ):
        raise ValueError(f"'{real.name}' looks like a credential or database file, so Jarvis won't touch it.")
    # Even if you allow the project folder itself, saved conversations and notes stay off limits.
    if real.is_relative_to(DATA_DIR) and not real.is_relative_to(DATA_DIR / "workspace"):
        raise ValueError("Jarvis's own data folder is off limits to the file tools.")
    return real


def check_size(path: Path, limit: int) -> None:
    size = os.path.getsize(path)
    if size > limit:
        raise ValueError(f"{path.name} is too large ({size / 1e6:.1f} MB, limit {limit / 1e6:.0f} MB).")
