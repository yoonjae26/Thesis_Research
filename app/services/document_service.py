"""Upload and ingestion (spec §3.4, §3.5, §8 step 4)."""
import logging
import uuid
from pathlib import Path

import pymupdf
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import NotFound, UploadError
from app.database.models import Document, DocumentChunk, ResearchProject, Source
from app.database.repositories import sources as source_repo
from app.rag import pdf_loader
from app.rag.chunker import chunk_pages
from app.rag.embeddings import get_embedder
from app.rag.text_cleaner import clean
from app.rag.vector_store import get_store

log = logging.getLogger(__name__)


def save_upload(db: Session, p: ResearchProject, filename: str, content_type: str | None, data: bytes,
                source_id: int | None = None) -> Document:
    s = get_settings()
    if len(p.documents) >= s.max_files_per_project:
        raise UploadError(f"Each project allows at most {s.max_files_per_project} files.")
    pdf_loader.validate_upload(filename, content_type, data, s.max_upload_mb)
    folder = s.upload_dir / p.id
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{uuid.uuid4().hex}.pdf"          # never reuse the user's file name on disk
    path.write_bytes(data)
    safe_name = Path(filename).name[:200]

    if source_id is not None:
        src = source_repo.get(db, p.id, source_id)
    else:
        title, authors = _pdf_meta(path, safe_name)
        src = Source(project_id=p.id, cite_key=source_repo.next_cite_key(db, p.id), provider="upload",
                     title=title, authors_json=authors, source_type="upload", verification_status="user_upload",
                     missing_fields=["doi", "year", "venue"] + ([] if authors else ["authors"]))
        db.add(src)
        db.flush()
    doc = Document(project_id=p.id, source_id=src.id, filename=safe_name, storage_path=str(path))
    db.add(doc)
    db.flush()
    try:
        with pymupdf.open(path) as d:
            doc.page_count = d.page_count
    except Exception:
        doc.processing_status, doc.error_message = "failed", "Could not open PDF."
    return doc


def _pdf_meta(path: Path, fallback: str) -> tuple[str, list[str]]:
    """Title/author only from the PDF's own metadata; otherwise the file name (never guessed)."""
    try:
        with pymupdf.open(path) as d:
            m = d.metadata or {}
        title = (m.get("title") or "").strip()
        author = (m.get("author") or "").strip()
        return (title if len(title) > 5 else fallback), ([a.strip() for a in author.split(";") if a.strip()] if author else [])
    except Exception:
        return fallback, []


def delete_document(db: Session, p: ResearchProject, document_id: int) -> None:
    doc = db.get(Document, document_id)
    if doc is None or doc.project_id != p.id:
        raise NotFound("Document not found.")
    get_store().delete(p.id, where={"document_id": doc.id})
    Path(doc.storage_path).unlink(missing_ok=True)
    src = db.get(Source, doc.source_id) if doc.source_id else None
    db.delete(doc)
    if src is not None and src.source_type == "upload":
        db.delete(src)


def _index(db: Session, p: ResearchProject, src: Source, doc: Document | None, pages: list[tuple[int | None, str]]) -> int:
    s = get_settings()
    chunks = chunk_pages(pages, s.chunk_size_chars, s.chunk_overlap_chars)
    if not chunks:
        return 0
    doc_id = doc.id if doc else 0
    ids = [f"s{src.id}-d{doc_id}-c{c.index}" for c in chunks]
    vecs = get_embedder().embed_documents([c.text for c in chunks])
    metas = [{"source_id": src.id, "cite_key": src.cite_key, "document_id": doc_id, "page": c.page or 0,
              "chunk_index": c.index} for c in chunks]
    get_store().add(p.id, ids, vecs, [c.text for c in chunks], metas)
    for c, vid in zip(chunks, ids):
        db.add(DocumentChunk(project_id=p.id, document_id=doc.id if doc else None, source_id=src.id,
                             chunk_index=c.index, page_number=c.page, content=c.text, vector_id=vid))
    return len(chunks)


def process(db: Session, p: ResearchProject, emit) -> dict:
    """(Re)index every selected source: abstracts from metadata and the text of uploaded PDFs."""
    store = get_store()
    store.delete(p.id)
    db.execute(delete(DocumentChunk).where(DocumentChunk.project_id == p.id))
    stats = {"abstracts": 0, "pdfs": 0, "chunks": 0, "failed": [], "no_text": []}
    selected = source_repo.list_for(db, p.id, selected_only=True)
    docs_by_src: dict[int, list[Document]] = {}
    for d in db.scalars(select(Document).where(Document.project_id == p.id)):
        docs_by_src.setdefault(d.source_id, []).append(d)

    for src in selected:
        if src.abstract:
            stats["chunks"] += _index(db, p, src, None, [(None, f"{src.title}. {src.abstract}")])
            stats["abstracts"] += 1
        for doc in docs_by_src.get(src.id, []):
            try:
                pages = pdf_loader.extract_pages(doc.storage_path)
                n = _index(db, p, src, doc, [(pg.page, clean(pg.text)) for pg in pages])
                doc.processing_status, doc.error_message = "processed", None
                stats["pdfs"] += 1
                stats["chunks"] += n
                emit(f"Indexed {doc.filename}: {n} chunks.")
            except UploadError as e:
                doc.processing_status, doc.error_message = "failed", e.message
                stats["failed"].append(f"{doc.filename}: {e.message}")
                emit(f"{doc.filename}: {e.message}", level="warning")
        if not src.abstract and not docs_by_src.get(src.id):
            stats["no_text"].append(src.cite_key)
    if stats["no_text"]:
        emit("No abstract or PDF for: " + ", ".join(stats["no_text"]) + " (not used as evidence).",
             level="warning")
    return stats
