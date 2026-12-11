from typing import Literal

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.agents import orchestrator
from app.api.schemas import ReportEdit, ReportOut, StepStarted
from app.database.repositories import projects as repo
from app.database.session import get_db
from app.services import report_service

router = APIRouter(prefix="/api/research/{project_id}", tags=["reports"])


@router.post("/report", response_model=StepStarted, status_code=202)
def generate(project_id: str):
    return StepStarted(run_id=orchestrator.start(project_id, "report"), step="report")


@router.get("/report", response_model=ReportOut)
def get_report(project_id: str, db: Session = Depends(get_db)):
    return report_service.current(db, repo.get(db, project_id).id)


@router.put("/report", response_model=ReportOut)
def edit_report(project_id: str, body: ReportEdit, db: Session = Depends(get_db)):
    r = report_service.save_edit(db, repo.get(db, project_id), body.content_markdown)
    db.commit()
    return r


@router.get("/export")
def export(project_id: str, format: Literal["md", "pdf"] = "md", db: Session = Depends(get_db)):
    path = report_service.export(db, repo.get(db, project_id), format)
    db.commit()
    media = "text/markdown; charset=utf-8" if format == "md" else "application/pdf"
    return FileResponse(path, media_type=media, filename=path.name)
