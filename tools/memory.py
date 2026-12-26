"""@tool save_note, search_notes, list_notes, delete_note: your notes, in ChromaDB.

Uses the shared embedding function in core/embeddings.py. tools/documents.py
(file search) uses its own "documents" collection, separate from these notes.
"""

import hashlib
from datetime import datetime, timezone

from langchain_core.tools import tool

from core.embeddings import open_collection
from core.redaction import contains_secret

MAX_NOTE_CHARS = 4000

_collection = None


def _get_collection():
    global _collection
    if _collection is None:
        _collection = open_collection("notes")
    return _collection


def _note_id(text: str) -> str:
    """The same note, whatever its case and spacing, always gets the same id."""
    return hashlib.sha256(" ".join(text.casefold().split()).encode()).hexdigest()[:16]


@tool
def save_note(text: str) -> str:
    """Save a short note for later. Only save what the user asked you to remember."""
    text = text.strip()
    if not text:
        return "Error: the note is empty."
    if len(text) > MAX_NOTE_CHARS:
        return f"Error: notes are limited to {MAX_NOTE_CHARS} characters."
    if contains_secret(text):
        return "Error: that looks like it contains an API key or token, so it was not saved."
    collection, note_id = _get_collection(), _note_id(text)
    if collection.get(ids=[note_id])["ids"]:
        return f"Already saved (id {note_id})."
    collection.add(documents=[text], ids=[note_id], metadatas=[{"created_at": datetime.now(timezone.utc).isoformat()}])
    return f"Saved (id {note_id})."


@tool
def search_notes(query: str, n_results: int = 5) -> str:
    """Search past notes by meaning, not exact keywords.

    Args:
        query: What you're trying to recall
        n_results: How many matches to return (1-20, default 5)
    """
    results = _get_collection().query(query_texts=[query], n_results=max(1, min(n_results, 20)))
    # Notes saved before duplicates were prevented can still repeat, so show each text once.
    found = {doc: note_id for note_id, doc in reversed(list(zip(results["ids"][0], results["documents"][0])))}
    if not found:
        return "No matching notes found."
    return "\n".join(f"- {doc} (id {note_id})" for doc, note_id in reversed(found.items()))


@tool
def list_notes(limit: int = 50) -> str:
    """List saved notes with their ids.

    Args:
        limit: How many to show (1-200, default 50)
    """
    collection = _get_collection()
    notes = collection.get(limit=max(1, min(limit, 200)))
    if not notes["ids"]:
        return "No notes saved."
    lines = [f"- {doc} (id {note_id})" for note_id, doc in zip(notes["ids"], notes["documents"])]
    return "\n".join([f"{collection.count()} note(s) saved:"] + lines)


@tool
def delete_note(note_id: str) -> str:
    """Delete one saved note for good, by its id (see list_notes or search_notes)."""
    collection = _get_collection()
    if not note_id or not collection.get(ids=[note_id])["ids"]:
        return f"No note with id {note_id}."
    collection.delete(ids=[note_id])
    return f"Deleted note {note_id}."
