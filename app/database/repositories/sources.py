from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFound
from app.database.models import DocumentChunk, Source


def list_for(db: Session, project_id: str, selected_only: bool = False) -> list[Source]:
    q = select(Source).where(Source.project_id == project_id)
    if selected_only:
        q = q.where(Source.selected.is_(True))
    return list(db.scalars(q.order_by(Source.id)))


def get(db: Session, project_id: str, source_id: int) -> Source:
    s = db.get(Source, source_id)
    if s is None or s.project_id != project_id:
        raise NotFound("Source not found in this project.")
    return s


def by_cite_key(db: Session, project_id: str) -> dict[str, Source]:
    return {s.cite_key: s for s in list_for(db, project_id)}


def next_cite_key(db: Session, project_id: str) -> str:
    keys = db.scalars(select(Source.cite_key).where(Source.project_id == project_id)).all()
    n = max((int(k[1:]) for k in keys if k[1:].isdigit()), default=0)
    return f"S{n + 1}"


def chunk_count(db: Session, source_id: int) -> int:
    return db.scalar(select(func.count()).select_from(DocumentChunk).where(DocumentChunk.source_id == source_id)) or 0
