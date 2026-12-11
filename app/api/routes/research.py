from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.agents import orchestrator, translator
from app.api.schemas import (EventOut, PlanOut, PlanUpdate, ProjectCreate, ProjectOut, ProjectUpdate, RunOut,
                             SourceOut, SourceSelect, StatusOut, StepStarted)
from app.core.exceptions import NotFound
from app.database.repositories import projects as repo
from app.database.repositories import sources as source_repo
from app.database.session import get_db
from app.services import research_service

router = APIRouter(prefix="/api/research", tags=["research"])


@router.post("", response_model=ProjectOut, status_code=201)
def create(body: ProjectCreate, db: Session = Depends(get_db)):
    p = research_service.create(db, body)
    db.commit()
    translator.translate_in_background([p.id])
    return p


@router.get("", response_model=list[ProjectOut])
def list_projects(db: Session = Depends(get_db)):
    return repo.list_all(db)


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(project_id: str, db: Session = Depends(get_db)):
    return repo.get(db, project_id)


@router.put("/{project_id}", response_model=ProjectOut)
def update(project_id: str, body: ProjectUpdate, db: Session = Depends(get_db)):
    p = research_service.update(db, project_id, body)
    db.commit()
    if p.display_i18n is None:
        translator.translate_in_background([p.id])
    return p


@router.delete("/{project_id}", status_code=204)
def delete(project_id: str, db: Session = Depends(get_db)):
    research_service.delete(db, project_id)
    db.commit()


def _start(project_id: str, step: str, chain: bool = False) -> StepStarted:
    return StepStarted(run_id=orchestrator.start(project_id, step, chain=chain), step=step)


@router.post("/{project_id}/plan", response_model=StepStarted, status_code=202)
def make_plan(project_id: str):
    return _start(project_id, "plan")


@router.get("/{project_id}/plan", response_model=PlanOut)
def get_plan(project_id: str, db: Session = Depends(get_db)):
    plan = repo.latest_plan(db, repo.get(db, project_id).id)
    if plan is None:
        raise NotFound("No plan yet.")
    return plan


@router.put("/{project_id}/plan", response_model=PlanOut)
def edit_plan(project_id: str, body: PlanUpdate, db: Session = Depends(get_db)):
    plan = research_service.update_plan(db, project_id, body.plan, body.approve)
    db.commit()
    return plan


@router.post("/{project_id}/search", response_model=StepStarted, status_code=202)
def search(project_id: str):
    return _start(project_id, "search")


@router.get("/{project_id}/sources", response_model=list[SourceOut])
def sources(project_id: str, db: Session = Depends(get_db)):
    return source_repo.list_for(db, repo.get(db, project_id).id)


@router.patch("/{project_id}/sources/{source_id}", response_model=SourceOut)
def select_source(project_id: str, source_id: int, body: SourceSelect, db: Session = Depends(get_db)):
    s = source_repo.get(db, project_id, source_id)
    s.selected = body.selected
    db.commit()
    return s


@router.post("/{project_id}/process", response_model=StepStarted, status_code=202)
def process(project_id: str, chain: bool = False):
    """chain=true continues with analysis and report generation."""
    return _start(project_id, "process", chain)


@router.post("/{project_id}/analyze", response_model=StepStarted, status_code=202)
def analyze(project_id: str, chain: bool = False):
    return _start(project_id, "analyze", chain)


@router.get("/{project_id}/analyses")
def analyses(project_id: str, db: Session = Depends(get_db)):
    p = repo.get(db, project_id)
    return {k: [a.content_json for a in repo.analyses(db, p.id, k)]
            for k in ("source_summary", "comparison", "synthesis", "search_log")}


@router.get("/{project_id}/status", response_model=StatusOut)
def status(project_id: str, db: Session = Depends(get_db)):
    p = repo.get(db, project_id)
    run = repo.latest_run(db, p.id)
    return StatusOut(project_status=p.status, run=RunOut.model_validate(run) if run else None,
                     events=[EventOut.model_validate(e) for e in repo.events(db, p.id, 60)])
