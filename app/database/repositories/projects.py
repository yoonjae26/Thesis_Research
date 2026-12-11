from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFound
from app.database.models import AgentEvent, Analysis, Report, ResearchPlan, ResearchProject, ResearchRun, now


def get(db: Session, project_id: str) -> ResearchProject:
    p = db.get(ResearchProject, project_id)
    if p is None:
        raise NotFound("Research project not found.")
    return p


def list_all(db: Session) -> list[ResearchProject]:
    return list(db.scalars(select(ResearchProject).order_by(ResearchProject.updated_at.desc())))


def touch(db: Session, p: ResearchProject, status: str | None = None) -> None:
    if status:
        p.status = status
    p.updated_at = now()


def latest_plan(db: Session, project_id: str) -> ResearchPlan | None:
    return db.scalars(select(ResearchPlan).where(ResearchPlan.project_id == project_id)
                      .order_by(ResearchPlan.version.desc())).first()


def latest_report(db: Session, project_id: str) -> Report | None:
    return db.scalars(select(Report).where(Report.project_id == project_id).order_by(Report.version.desc())).first()


def analyses(db: Session, project_id: str, kind: str | None = None) -> list[Analysis]:
    q = select(Analysis).where(Analysis.project_id == project_id)
    if kind:
        q = q.where(Analysis.analysis_type == kind)
    return list(db.scalars(q.order_by(Analysis.id)))


def latest_run(db: Session, project_id: str) -> ResearchRun | None:
    return db.scalars(select(ResearchRun).where(ResearchRun.project_id == project_id)
                      .order_by(ResearchRun.id.desc())).first()


def events(db: Session, project_id: str, limit: int = 100) -> list[AgentEvent]:
    rows = db.scalars(select(AgentEvent).where(AgentEvent.project_id == project_id)
                      .order_by(AgentEvent.id.desc()).limit(limit))
    return list(reversed(list(rows)))
