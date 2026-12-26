"""Saved conversations: opening the database, listing, deleting and pruning.

Each conversation has its own thread id (terminal, voice-loop, whatsapp-<chat id>),
so nothing said in one is visible in another.
"""

import sqlite3
from datetime import datetime, timedelta, timezone

from langgraph.checkpoint.sqlite import SqliteSaver

from config import DATA_DIR, ensure_data_dir

DB_PATH = DATA_DIR / "jarvis.db"


def open_checkpointer() -> SqliteSaver:
    ensure_data_dir()
    connection = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    connection.execute("PRAGMA secure_delete=ON")  # overwrite deleted rows instead of leaving them on disk
    saver = SqliteSaver(connection)
    saver.setup()
    try:
        DB_PATH.chmod(0o600)
    except OSError:
        pass
    return saver


def _with_saver(action):
    saver = open_checkpointer()
    try:
        result = action(saver)
        # Fold the write-ahead log back in, otherwise deleted text survives in jarvis.db-wal.
        saver.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return result
    finally:
        saver.conn.close()


def list_conversations() -> list[tuple[str, str]]:
    """[(thread id, time of the last message)], newest first."""

    def read(saver):
        ids = [row[0] for row in saver.conn.execute("SELECT DISTINCT thread_id FROM checkpoints")]
        found = []
        for thread_id in ids:
            latest = saver.get_tuple({"configurable": {"thread_id": thread_id}})
            found.append((thread_id, latest.checkpoint["ts"] if latest else ""))
        return sorted(found, key=lambda item: item[1], reverse=True)

    return _with_saver(read)


def delete_conversation(thread_id: str) -> None:
    _with_saver(lambda saver: saver.delete_thread(thread_id))


def prune_conversations(days: int) -> list[str]:
    """Deletes conversations with no activity for `days` days. Returns their ids."""
    if days < 1:
        raise ValueError("days must be at least 1")
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    old = [tid for tid, ts in list_conversations() if ts and datetime.fromisoformat(ts) < cutoff]
    for thread_id in old:
        delete_conversation(thread_id)
    return old
