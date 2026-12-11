"""sentence-transformers embeddings (multilingual E5: vi / en / ko)."""
from abc import ABC, abstractmethod
from functools import lru_cache


class Embedder(ABC):
    @abstractmethod
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    @abstractmethod
    def embed_query(self, text: str) -> list[float]: ...


class SentenceTransformerEmbedder(Embedder):
    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer
        self.name = model_name
        self.model = SentenceTransformer(model_name)
        self.e5 = "e5" in model_name.lower()     # E5 models expect "query:" / "passage:" prefixes

    def embed_documents(self, texts):
        t = [f"passage: {x}" for x in texts] if self.e5 else texts
        return self.model.encode(t, normalize_embeddings=True, batch_size=32).tolist()

    def embed_query(self, text):
        t = f"query: {text}" if self.e5 else text
        return self.model.encode([t], normalize_embeddings=True)[0].tolist()


_override: Embedder | None = None


@lru_cache
def _default(name: str) -> Embedder:
    return SentenceTransformerEmbedder(name)


def get_embedder() -> Embedder:
    if _override is not None:
        return _override
    from app.core.config import get_settings
    return _default(get_settings().embedding_model)


def set_embedder_override(e: Embedder | None) -> None:
    global _override
    _override = e
