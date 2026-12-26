"""Notes, indexed files and saved conversations. Real ChromaDB and SQLite on temporary folders, fake embeddings."""

import hashlib
import importlib.util

import pytest
from chromadb.api.types import EmbeddingFunction
from langchain_core.messages import AIMessage

from conftest import ROOT, ScriptedModel
from core import sessions
from core.runner import ask_jarvis
from tools import memory


class WordEmbedding(EmbeddingFunction):
    """Texts that share words end up close together. Enough to check retrieval without a real model."""

    def __init__(self):
        pass

    def __call__(self, input):
        vectors = []
        for text in input:
            vector = [0.001] * 64
            for word in text.lower().split():
                vector[int(hashlib.md5(word.strip(".,?").encode()).hexdigest(), 16) % 64] += 1.0
            vectors.append(vector)
        return vectors


def collection(tmp_path, name):
    import chromadb
    from chromadb.config import Settings

    client = chromadb.PersistentClient(path=str(tmp_path / "chroma"), settings=Settings(anonymized_telemetry=False))
    return client.get_or_create_collection(name, embedding_function=WordEmbedding())


@pytest.fixture
def notes(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "_collection", collection(tmp_path, "notes"))
    return memory


@pytest.fixture
def documents(tmp_path, monkeypatch):
    # conftest replaces the importable module, so load the real one under another name
    spec = importlib.util.spec_from_file_location("documents_under_test", ROOT / "tools" / "documents.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module._collection = collection(tmp_path, "documents")
    monkeypatch.setattr("config.settings.jarvis_file_roots", str(tmp_path / "files"))
    (tmp_path / "files").mkdir()
    return module


def test_save_find_delete(notes):
    saved = notes.save_note.invoke({"text": "The spare key is with Bilal."})
    notes.save_note.invoke({"text": "Dentist moved to March."})
    note_id = saved.split("id ")[1].rstrip(").")
    assert notes.search_notes.invoke({"query": "spare key", "n_results": 1}).startswith("- The spare key is with Bilal.")
    assert "2 note(s)" in notes.list_notes.invoke({})
    assert "Deleted" in notes.delete_note.invoke({"note_id": note_id})
    assert "Bilal" not in notes.list_notes.invoke({}) and "No note" in notes.delete_note.invoke({"note_id": note_id})


def test_the_same_note_is_stored_once(notes):
    notes.save_note.invoke({"text": "Buy milk"})
    assert "Already saved" in notes.save_note.invoke({"text": "  buy   MILK "})
    assert "1 note(s)" in notes.list_notes.invoke({})


def test_older_duplicates_are_shown_once(notes):
    notes._collection.add(documents=["Buy milk", "Buy milk"], ids=["old-1", "old-2"])
    assert notes.search_notes.invoke({"query": "milk"}).count("Buy milk") == 1


@pytest.mark.parametrize("text", ["my key is sk-abcdefghijklmnopqrstuv", "token test-key-not-real", "   ", "x" * 5000])
def test_secrets_and_bad_notes_are_not_saved(notes, text):
    assert notes.save_note.invoke({"text": text}).startswith("Error") and notes._collection.count() == 0


def test_result_counts_are_bounded(notes):
    notes.save_note.invoke({"text": "one"})
    assert "one" in notes.search_notes.invoke({"query": "one", "n_results": -5})


def test_index_search_replace_and_delete_a_file(documents, tmp_path):
    path = tmp_path / "files" / "trip.txt"
    path.write_text("The flight to Istanbul leaves on Friday. " * 60)
    first = documents.ingest_local_file.invoke({"path": "trip.txt"})
    count = documents._collection.count()
    assert f"{count} chunk(s)" in first and count > 1
    documents.ingest_local_file.invoke({"path": "trip.txt"})
    assert documents._collection.count() == count, "indexing the same file again must not duplicate it"

    path.write_text("The flight is cancelled.")
    documents.ingest_local_file.invoke({"path": "trip.txt"})
    assert "Istanbul" not in documents.search_documents.invoke({"query": "flight Istanbul"}), "old contents are replaced"
    assert "trip.txt (via computer, 1 chunk(s))" in documents.list_documents.invoke({})
    assert "Removed" in documents.delete_document.invoke({"filename": "trip.txt"})
    assert path.exists() and "Nothing relevant" in documents.search_documents.invoke({"query": "flight"})


def test_files_outside_the_allowed_folder_are_not_indexed(documents, tmp_path):
    (tmp_path / "private.txt").write_text("salary")
    assert "outside the folders" in documents.ingest_local_file.invoke({"path": str(tmp_path / "private.txt")})
    assert "File not found" in documents.ingest_local_file.invoke({"path": "missing.txt"})
    assert documents._collection.count() == 0


def test_chunks_cover_the_text_without_a_repeated_tail(documents):
    text = "".join(chr(97 + i % 26) for i in range(1850))
    chunks = documents._chunk_text(text)
    assert len(chunks) == 2 and chunks[0] + chunks[1][documents.CHUNK_OVERLAP :] == text


# -- saved conversations -----------------------------------------------------------------------------------


@pytest.fixture
def database(tmp_path, monkeypatch):
    monkeypatch.setattr(sessions, "DB_PATH", tmp_path / "jarvis.db")
    return tmp_path


def talk(*threads):
    from core.factory import build_agent

    model = ScriptedModel(script=[AIMessage("noted")] * len(threads), seen=[])
    saver = sessions.open_checkpointer()
    agent = build_agent(model=model, tools=[], checkpointer=saver)
    for thread in threads:
        ask_jarvis(agent, f"UNIQUE-SECRET-{thread}", thread)
    saver.conn.close()


def on_disk(folder):
    return b"".join(p.read_bytes() for p in folder.glob("jarvis.db*"))


def test_deleting_a_conversation_removes_it_from_disk(database):
    talk("whatsapp-a", "whatsapp-b")
    assert b"UNIQUE-SECRET-whatsapp-a" in on_disk(database)
    sessions.delete_conversation("whatsapp-a")
    assert [t for t, _ in sessions.list_conversations()] == ["whatsapp-b"]
    assert b"UNIQUE-SECRET-whatsapp-a" not in on_disk(database) and b"UNIQUE-SECRET-whatsapp-b" in on_disk(database)


def test_pruning_keeps_recent_conversations(database, monkeypatch):
    talk("old", "new")
    monkeypatch.setattr(sessions, "list_conversations", lambda: [("old", "2020-01-01T00:00:00+00:00"), ("new", "2999-01-01T00:00:00+00:00")])
    assert sessions.prune_conversations(30) == ["old"]
    with pytest.raises(ValueError):
        sessions.prune_conversations(0)
