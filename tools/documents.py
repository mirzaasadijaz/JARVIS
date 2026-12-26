"""Search over your own files.

@tool ingest_local_file, search_documents, list_documents, delete_document, plus
ingest_file(), which whatsapp_server/webhook.py calls when you send Jarvis a file.

Extracts text from PDF, DOCX, XLSX, images (OCR via Tesseract) and plain
text/markdown, splits it into overlapping chunks, and stores each chunk in its
own ChromaDB collection, separate from the short notes in tools/memory.py.
What these files say is treated as untrusted content (core/untrusted.py).
"""

import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path

import openpyxl
import pytesseract
from docx import Document as DocxDocument
from langchain_core.tools import tool
from PIL import Image
from pypdf import PdfReader

from core.embeddings import open_collection
from core.safe_paths import MAX_INGEST_BYTES, check_size, resolve_allowed

_COLLECTION_NAME = "documents"
CHUNK_SIZE = 1000  # characters per chunk
CHUNK_OVERLAP = 150  # characters shared between consecutive chunks
MAX_TEXT_CHARS = 1_000_000  # a small file can unpack to an enormous text

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".txt", ".md", ".png", ".jpg", ".jpeg"}

_collection = None


def _get_collection():
    global _collection
    if _collection is None:
        _collection = open_collection(_COLLECTION_NAME)
    return _collection


def _extract_text(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        reader = PdfReader(path)
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    if ext == ".docx":
        doc = DocxDocument(path)
        return "\n".join(p.text for p in doc.paragraphs)
    if ext == ".xlsx":
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
        lines = []
        for sheet in wb.worksheets:
            for row in sheet.iter_rows(values_only=True):
                lines.append(", ".join(str(c) for c in row if c is not None))
        wb.close()
        return "\n".join(lines)
    if ext in {".png", ".jpg", ".jpeg"}:
        # OCR only — good for scans/screenshots with clear text. For
        # messier photos (whiteboards, handwriting), swap this for a
        # Claude vision call instead; nothing else here needs to change.
        try:
            with Image.open(path) as image:  # closed afterwards, so the file can be deleted on Windows
                return pytesseract.image_to_string(image)
        except pytesseract.TesseractNotFoundError:
            # ValueError is this module's "tell the user" error (the webhook replies with it as-is).
            raise ValueError(
                "I can't read text from images yet: the Tesseract OCR program isn't installed on the "
                "Jarvis computer (Windows installer: github.com/UB-Mannheim/tesseract/wiki)."
            ) from None
    if ext in {".txt", ".md"}:
        with open(path, encoding="utf-8", errors="ignore") as f:
            return f.read()
    raise ValueError(f"Unsupported file type: {ext} (supported: {sorted(SUPPORTED_EXTENSIONS)})")


def _chunk_text(text: str, chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    text = text.strip()
    if not text:
        return []
    chunks = []
    start = 0
    while start < len(text):
        chunks.append(text[start : start + chunk_size])
        if start + chunk_size >= len(text):
            break  # the rest would only repeat the end of this chunk
        start += chunk_size - overlap
    return chunks


def store_text(text: str, filename: str, source: str) -> int:
    """Chunks and stores already-extracted text. Storing the same file again replaces it."""
    if len(text) > MAX_TEXT_CHARS:
        raise ValueError(f"{filename} contains too much text to index (limit {MAX_TEXT_CHARS} characters).")
    chunks = _chunk_text(text)
    if not chunks:
        return 0
    collection = _get_collection()
    ids = [hashlib.sha256(f"{source}\0{filename}\0{i}\0{chunk}".encode()).hexdigest() for i, chunk in enumerate(chunks)]
    now = datetime.now(timezone.utc).isoformat()
    metadatas = [
        {"source_file": filename, "source": source, "chunk_index": i, "ingested_at": now} for i in range(len(chunks))
    ]
    previous = set(collection.get(where={"$and": [{"source_file": filename}, {"source": source}]}, include=[])["ids"])
    for i in range(0, len(chunks), 100):  # the embedding API limits how much fits in one request
        collection.upsert(documents=chunks[i : i + 100], ids=ids[i : i + 100], metadatas=metadatas[i : i + 100])
    outdated = list(previous - set(ids))
    if outdated:
        collection.delete(ids=outdated)
    return len(chunks)


def ingest_file(path: str, source: str = "computer") -> int:
    """Extracts, chunks, and stores a file. Returns the number of chunks
    stored (0 if the file had no extractable text). `source` is plain
    metadata — "computer" or "whatsapp" — so search results can say
    where something came from. This is the function
    whatsapp_server/webhook.py calls directly; ingest_local_file below
    is the @tool wrapper for the agent to call the same thing on request.
    """
    check_size(Path(path), MAX_INGEST_BYTES)
    text = _extract_text(path)
    return store_text(text, os.path.basename(path), source)


@tool
def ingest_local_file(path: str) -> str:
    """Read a file from an allowed folder (PDF, DOCX, XLSX, TXT, MD, or an
    image) and make its contents searchable for future questions.

    Args:
        path: Full path, or a path relative to the first allowed folder
    """
    try:
        real = resolve_allowed(path)
        if not real.is_file():
            return f"File not found: {path}"
        count = ingest_file(str(real), source="computer")
    except ValueError as e:
        return str(e)
    if count == 0:
        return f"No text could be extracted from {os.path.basename(path)}."
    return f"Ingested {os.path.basename(path)}: {count} chunk(s) now searchable."


@tool
def search_documents(query: str, n_results: int = 5) -> str:
    """Search everything ingested from WhatsApp and the computer to help
    answer a question. Returns the most relevant passages, each labeled
    with its source file and where it came from.

    Args:
        query: What you're trying to find or answer
        n_results: How many passages to return (1-20, default 5)
    """
    results = _get_collection().query(query_texts=[query], n_results=max(1, min(n_results, 20)))
    documents = results.get("documents", [[]])[0]
    metadatas = results.get("metadatas", [[]])[0]
    if not documents:
        return "Nothing relevant found in ingested documents."
    return "\n\n".join(
        f"[{meta.get('source_file', '?')}, via {meta.get('source', '?')}]:\n{doc}"
        for doc, meta in zip(documents, metadatas)
    )


@tool
def list_documents() -> str:
    """List the files that have been indexed for search."""
    counts: dict = {}
    for meta in _get_collection().get(include=["metadatas"])["metadatas"]:
        key = (meta.get("source_file", "?"), meta.get("source", "?"))
        counts[key] = counts.get(key, 0) + 1
    if not counts:
        return "No files are indexed."
    return "\n".join(f"- {name} (via {source}, {n} chunk(s))" for (name, source), n in sorted(counts.items()))


@tool
def delete_document(filename: str) -> str:
    """Remove a file from the search index by its exact name (see list_documents). The file itself is not touched."""
    collection = _get_collection()
    ids = collection.get(where={"source_file": filename}, include=[])["ids"]
    if not ids:
        return f"No indexed file is called {filename}."
    collection.delete(ids=ids)
    return f"Removed {filename} from the index ({len(ids)} chunk(s))."
