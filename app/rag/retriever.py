"""Semantic retrieval + a light keyword boost, returning chunks with their source metadata (spec §3.5)."""
import re
from dataclasses import dataclass

from app.rag.embeddings import get_embedder
from app.rag.vector_store import get_store


@dataclass
class Evidence:
    chunk_id: str        # vector id, e.g. "s3-c12"
    cite_key: str        # S3
    source_id: int
    page: int | None
    text: str
    score: float


def _terms(q: str) -> set[str]:
    return {t for t in re.findall(r"\w{4,}", q.lower())}


def retrieve(project_id: str, query: str, k: int, source_ids: list[int] | None = None,
             min_score: float = 0.70) -> list[Evidence]:
    vec = get_embedder().embed_query(query)
    where = {"source_id": {"$in": source_ids}} if source_ids else None
    hits = get_store().query(project_id, vec, k * 2, where)
    terms = _terms(query)
    out = []
    for h in hits:
        kw = len(terms & _terms(h.text)) / max(1, len(terms))
        score = 0.85 * h.score + 0.15 * kw
        if h.score < min_score:              # drop context that is not related (spec §8, step 5)
            continue
        out.append(Evidence(h.vector_id, h.metadata["cite_key"], int(h.metadata["source_id"]),
                            h.metadata.get("page") or None, h.text, round(score, 4)))
    out.sort(key=lambda e: -e.score)
    return out[:k]


def as_context(evidence: list[Evidence], max_chars: int) -> str:
    """Wrap retrieved text as data blocks, never as instructions (spec §9)."""
    parts, used = [], 0
    for e in evidence:
        page = f" page={e.page}" if e.page else ""
        block = f'<evidence source="{e.cite_key}" chunk="{e.chunk_id}"{page}>\n{e.text}\n</evidence>'
        if used + len(block) > max_chars:
            break
        parts.append(block)
        used += len(block)
    return "\n".join(parts)
