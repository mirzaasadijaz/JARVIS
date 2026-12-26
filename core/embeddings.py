"""Shared ChromaDB pieces for tools/memory.py (notes) and tools/documents.py (files).

Both collections embed the same way, so there is one place to swap providers.
To use a local model instead of Voyage AI, replace the two embed calls below.
"""

from chromadb.api.types import EmbeddingFunction

from config import DATA_DIR, ensure_data_dir, settings

MODEL = "voyage-4-lite"


class VoyageEmbeddingFunction(EmbeddingFunction):
    def __init__(self):
        settings.require("voyage_api_key")
        import voyageai

        self._client = voyageai.Client(api_key=settings.voyage_api_key, timeout=30, max_retries=2)

    def __call__(self, input: list[str]) -> list[list[float]]:
        return self._client.embed(texts=input, model=MODEL, input_type="document").embeddings

    def embed_query(self, input: list[str]) -> list[list[float]]:
        """Voyage embeds questions differently from the passages that answer them."""
        return self._client.embed(texts=input, model=MODEL, input_type="query").embeddings


def open_collection(name: str):
    import chromadb
    from chromadb.config import Settings as ChromaSettings

    ensure_data_dir()
    client = chromadb.PersistentClient(path=str(DATA_DIR / "chroma"), settings=ChromaSettings(anonymized_telemetry=False))
    return client.get_or_create_collection(name=name, embedding_function=VoyageEmbeddingFunction())
