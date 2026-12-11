from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import DocumentOut
from app.core.config import get_settings
from app.core.exceptions import UploadError
from app.database.models import Document
from app.database.repositories import projects as repo
from app.database.session import get_db
from app.services import document_service

router = APIRouter(prefix="/api/research/{project_id}/documents", tags=["documents"])


@router.post("", response_model=DocumentOut, status_code=201)
async def upload(project_id: str, file: UploadFile = File(...), source_id: int | None = Form(None),
                 db: Session = Depends(get_db)):
    p = repo.get(db, project_id)
    limit = get_settings().max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise UploadError(f"File exceeds the {get_settings().max_upload_mb} MB limit.")
    doc = document_service.save_upload(db, p, file.filename or "upload.pdf", file.content_type, data, source_id)
    db.commit()
    return doc


@router.get("", response_model=list[DocumentOut])
def list_documents(project_id: str, db: Session = Depends(get_db)):
    p = repo.get(db, project_id)
    return list(db.scalars(select(Document).where(Document.project_id == p.id).order_by(Document.id)))


@router.delete("/{document_id}", status_code=204)
def delete(project_id: str, document_id: int, db: Session = Depends(get_db)):
    document_service.delete_document(db, repo.get(db, project_id), document_id)
    db.commit()
