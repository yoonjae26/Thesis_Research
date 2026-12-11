"""Research project CRUD and plan editing (spec §3.1, §3.2)."""
import shutil

from sqlalchemy.orm import Session

from app.api.schemas import PlanBody, ProjectCreate, ProjectUpdate
from app.core.config import get_settings
from app.core.exceptions import InvalidState, NotFound
from app.database.models import ResearchPlan, ResearchProject
from app.database.repositories import projects as repo
from app.rag.vector_store import get_store


def create(db: Session, body: ProjectCreate) -> ResearchProject:
    p = ResearchProject(**body.model_dump())
    db.add(p)
    db.flush()
    return p


def update(db: Session, project_id: str, body: ProjectUpdate) -> ResearchProject:
    p = repo.get(db, project_id)
    changes = body.model_dump(exclude_none=True)
    if {"title", "research_question", "scope"} & changes.keys():
        p.display_i18n = None             # translations are redone by the routes layer
    for k, v in changes.items():
        setattr(p, k, v)
    repo.touch(db, p)
    return p


def delete(db: Session, project_id: str) -> None:
    """Delete the project with its files, vectors and exports (spec §13 deletion policy)."""
    p = repo.get(db, project_id)
    run = repo.latest_run(db, project_id)
    if run and run.status == "running":
        raise InvalidState("Cannot delete while a step is running.")
    s = get_settings()
    get_store().delete(p.id)
    for d in (s.upload_dir / p.id, s.export_dir / p.id):
        shutil.rmtree(d, ignore_errors=True)
    db.delete(p)


def update_plan(db: Session, project_id: str, plan: PlanBody | None, approve: bool) -> ResearchPlan:
    p = repo.get(db, project_id)
    last = repo.latest_plan(db, project_id)
    if last is None:
        raise NotFound("No plan yet. Create a plan first.")
    if plan is not None:
        new = ResearchPlan(project_id=p.id, plan_json=plan.model_dump(), version=last.version + 1,
                           approved_by_user=approve)
        db.add(new)
        db.flush()
        last = new
    elif approve:
        last.approved_by_user = True
    repo.touch(db, p)
    return last
