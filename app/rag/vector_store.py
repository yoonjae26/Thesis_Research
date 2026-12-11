"""Vector store interface with a ChromaDB implementation (one collection per project)."""
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class Hit:
    vector_id: str
    text: str
    metadata: dict
    score: float      # cosine similarity, higher is better


class VectorStore(ABC):
    @abstractmethod
    def add(self, project_id: str, ids: list[str], vectors: list[list[float]], texts: list[str], metas: list[dict]): ...

    @abstractmethod
    def query(self, project_id: str, vector: list[float], k: int, where: dict | None = None) -> list[Hit]: ...

    @abstractmethod
    def delete(self, project_id: str, where: dict | None = None): ...


class ChromaStore(VectorStore):
    def __init__(self, path: str):
        import chromadb
        from chromadb.config import Settings as CS
        self.client = chromadb.PersistentClient(path=path, settings=CS(anonymized_telemetry=False))

    def _col(self, project_id: str):
        return self.client.get_or_create_collection(f"p_{project_id}", metadata={"hnsw:space": "cosine"})

    def add(self, project_id, ids, vectors, texts, metas):
        if ids:
            self._col(project_id).upsert(ids=ids, embeddings=vectors, documents=texts, metadatas=metas)

    def query(self, project_id, vector, k, where=None):
        col = self._col(project_id)
        n = col.count()
        if n == 0:
            return []
        r = col.query(query_embeddings=[vector], n_results=min(k, n), where=where or None)
        return [Hit(i, d, m, 1 - dist) for i, d, m, dist in
                zip(r["ids"][0], r["documents"][0], r["metadatas"][0], r["distances"][0])]

    def delete(self, project_id, where=None):
        if where is None:
            try:
                self.client.delete_collection(f"p_{project_id}")
            except Exception:
                pass
        else:
            self._col(project_id).delete(where=where)


_store: VectorStore | None = None


def get_store() -> VectorStore:
    global _store
    if _store is None:
        from app.core.config import get_settings
        _store = ChromaStore(str(get_settings().vector_dir))
    return _store


def set_store(s: VectorStore | None) -> None:
    global _store
    _store = s
