"""Research Orchestrator (spec §8): a fixed state machine over the allowed steps only.

plan -> (user approves / edits) -> search -> (user selects sources, uploads PDFs) -> process -> analyze -> report

Each step runs in a worker thread, writes a ResearchRun row and visible AgentEvents, stores its own
output, and fails cleanly with a user-facing message. Steps can be re-run individually; no loop is unbounded."""
import logging
import threading
import time

import copy

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.agents import analysis_agent, citation_agent, planner, report_agent, search_agent
from app.core.config import get_settings
from app.core.exceptions import AppError, InvalidState
from app.database.models import AgentEvent, Analysis, Report, ResearchPlan, ResearchRun, now
from app.database.repositories import projects as repo
from app.database.repositories import sources as source_repo
from app.database.session import session_scope
from app.services import document_service

log = logging.getLogger(__name__)

STEPS = ("plan", "search", "process", "analyze", "report")
LABEL = {"plan": "Analyzing the question and creating a plan", "search": "Searching for literature",
         "process": "Reading and indexing documents", "analyze": "Synthesizing",
         "report": "Writing the report and checking citations"}


class StepTimeout(AppError):
    code = "timeout"


class Emitter:
    def __init__(self, db: Session, project_id: str, run: ResearchRun, step: str, timeout: float):
        self.db, self.pid, self.run, self.step, self.t0, self.timeout = db, project_id, run, step, time.time(), timeout

    def __call__(self, message: str, level: str = "info") -> None:
        if time.time() - self.t0 > self.timeout:
            raise StepTimeout(f"Step '{self.step}' exceeded {int(self.timeout)} seconds and was stopped.")
        self.db.add(AgentEvent(project_id=self.pid, step=self.step, level=level, message=message))
        self.run.progress_message = message
        self.db.commit()


def _guard(db: Session, project_id: str, step: str) -> None:
    run = repo.latest_run(db, project_id)
    if run and run.status == "running":
        raise InvalidState(f"Step '{run.step}' is still running. Wait for it to finish.")
    if step == "search":
        plan = repo.latest_plan(db, project_id)
        if not plan or not plan.approved_by_user:
            raise InvalidState("Confirm the plan before searching.")
    if step == "process" and not source_repo.list_for(db, project_id, selected_only=True):
        raise InvalidState("No sources selected yet. Run a search or upload PDFs.")
    if step == "analyze" and not db.query(analysis_agent.DocumentChunk).filter_by(project_id=project_id).first():
        raise InvalidState("No documents indexed yet. Run the document processing step.")
    if step == "report" and not repo.analyses(db, project_id, "source_summary"):
        raise InvalidState("No analysis results yet. Run the analysis step.")


def start(project_id: str, step: str, *, chain: bool = False, background: bool = True) -> int:
    """Validate and launch a step. chain=True continues process -> analyze -> report."""
    if step not in STEPS:
        raise AppError(f"Invalid step: {step}")
    with session_scope() as db:
        p = repo.get(db, project_id)
        _guard(db, project_id, step)
        run = ResearchRun(project_id=p.id, step=step, current_step=step, progress_message=LABEL[step])
        db.add(run)
        repo.touch(db, p, "running")
        db.flush()
        run_id = run.id
    if background:
        threading.Thread(target=_execute, args=(project_id, run_id, step, chain), daemon=True).start()
    else:
        _execute(project_id, run_id, step, chain)
    return run_id


def _execute(project_id: str, run_id: int, step: str, chain: bool) -> None:
    s = get_settings()
    nxt = None
    with session_scope() as db:
        run = db.get(ResearchRun, run_id)
        p = repo.get(db, project_id)
        emit = Emitter(db, project_id, run, step, s.step_timeout_s)
        try:
            emit(LABEL[step])
            {"plan": _plan, "search": _search, "process": _process, "analyze": _analyze, "report": _report}[step](db, p, emit)
            run.status, run.finished_at = "completed", now()
            emit("Completed")
            repo.touch(db, p, "completed" if step == "report" else "draft")
            if chain and step in ("process", "analyze"):
                nxt = STEPS[STEPS.index(step) + 1]
        except AppError as e:
            db.rollback()
            _fail(db, project_id, run_id, step, e.message)
        except Exception as e:  # never leak a stack trace to the client; keep it in the server log
            log.exception("step %s failed", step)
            db.rollback()
            _fail(db, project_id, run_id, step, f"Internal error ({type(e).__name__}). See the server log.")
    if nxt:
        try:
            start(project_id, nxt, chain=True, background=False)
        except AppError as e:
            log.warning("chain stopped: %s", e.message)


def _fail(db: Session, project_id: str, run_id: int, step: str, message: str) -> None:
    run = db.get(ResearchRun, run_id)
    run.status, run.error_message, run.finished_at = "failed", message, now()
    db.add(AgentEvent(project_id=project_id, step=step, level="error", message=message))
    repo.touch(db, repo.get(db, project_id), "failed")
    db.commit()


def recover_interrupted() -> int:
    """Runs left 'running' by a previous server process can never finish (their worker thread died with it).
    Mark them failed at startup so the user sees why and can run the step again."""
    from sqlalchemy import select

    from app.database.session import session_scope
    with session_scope() as db:
        runs = db.scalars(select(ResearchRun).where(ResearchRun.status == "running")).all()
        for run in runs:
            _fail(db, run.project_id, run.id, run.step,
                  "Step interrupted because the server restarted. Run this step again.")
        return len(runs)


# ---------------- steps ----------------

def _plan(db, p, emit):
    plan = planner.make_plan(p)
    last = repo.latest_plan(db, p.id)
    db.add(ResearchPlan(project_id=p.id, plan_json=plan, version=(last.version + 1) if last else 1))
    emit(f"Plan has {len(plan['sub_questions'])} sub-questions and {len(plan['search_queries'])} search queries.")


def _search(db, p, emit):
    plan = repo.latest_plan(db, p.id).plan_json
    res = search_agent.discover(db, p, plan, emit)
    db.add(Analysis(project_id=p.id, analysis_type="search_log", content_json=res))
    emit(f"Found {res['found']} records, {res['unique']} after removing duplicates. Screened {res['screened']}, "
         f"selected {res['added']} sources, excluded {res['excluded']} (excluded sources can be re-selected).")
    if res["added"] == 0 and not source_repo.list_for(db, p.id):
        emit("No relevant literature found. Edit the search queries in the plan.", level="warning")


def _process(db, p, emit):
    st = document_service.process(db, p, emit)
    emit(f"Indexed {st['chunks']} chunks from {st['abstracts']} abstracts and {st['pdfs']} PDFs.")
    if st["chunks"] == 0:
        raise AppError("Nothing to index: no source has an abstract or PDF.")


def _analyze(db, p, emit):
    s = get_settings()
    db.execute(delete(Analysis).where(Analysis.project_id == p.id,
                                      Analysis.analysis_type.in_(["source_summary", "comparison", "synthesis"])))
    plan = repo.latest_plan(db, p.id).plan_json
    srcs = [x for x in source_repo.list_for(db, p.id, selected_only=True)][: s.max_sources_to_analyze]
    summaries = analysis_agent.summarize_sources(db, p, srcs, emit)
    db.commit()
    analysis_agent.compare(db, p, summaries, emit)
    db.commit()
    analysis_agent.synthesize(db, p, plan["sub_questions"], [x.id for x in srcs], emit)


def _report(db, p, emit):
    plan = repo.latest_plan(db, p.id).plan_json
    srcs = source_repo.list_for(db, p.id)
    summaries = [a.content_json for a in repo.analyses(db, p.id, "source_summary")]
    comp = next(iter(a.content_json for a in repo.analyses(db, p.id, "comparison")), None)
    synth = [a.content_json for a in repo.analyses(db, p.id, "synthesis")]
    search_log = next(iter(a.content_json for a in reversed(repo.analyses(db, p.id, "search_log"))), None)

    emit("Checking DOIs with Crossref.")
    doi = citation_agent.verify_dois(db, [x for x in srcs if x.selected], emit)
    emit("Writing the report.")
    nar = report_agent.write_narrative(p, plan, summaries, comp, synth)
    valid = {x["cite_key"] for x in summaries}
    dropped: list[dict] = []
    narrative = {k: analysis_agent.clean_points(getattr(nar, k), valid, dropped) for k in nar.model_fields}
    synth = copy.deepcopy(synth)            # revisions apply to this report only, the stored analysis stays as is

    emit("Checking citations.")
    by_key = {x.cite_key: x for x in srcs}
    points = [pt for s_ in synth for pt in s_["paragraphs"]] + \
             [pt for k in ("executive_summary", "discussion", "conclusion") for pt in narrative[k]]
    claims = [{"text": pt["text"], "citations": pt["citations"], "point": pt,
               "source_ids": [by_key[k].id for k in pt["citations"] if k in by_key]} for pt in points if pt["citations"]]
    support = citation_agent.support_checks(p, claims, get_settings().max_support_checks, emit, revise=True)
    flag = report_agent.L[p.language]["unsup"]
    for c, r in zip(claims, support):        # support_checks keeps claim order and updates c in place
        pt = c["point"]
        pt["text"], pt["citations"] = c["text"], c["citations"]
        if r["verdict"] == "not_supported":
            pt["unsupported"] = flag
    for s_ in synth:
        s_["paragraphs"] = [pt for pt in s_["paragraphs"] if pt["text"].strip()]
    for k in narrative:
        narrative[k] = [pt for pt in narrative[k] if pt["text"].strip()]

    md, sections = report_agent.assemble(p, plan, search_log, srcs, summaries, comp, synth, narrative)
    check = citation_agent.validate_markdown(sections, by_key)
    check["support"] = support
    check["dropped_citations"] = dropped + sum((s.get("dropped_citations", []) for s in synth), []) + \
        ((comp or {}).get("dropped_citations") or [])
    check["doi"] = doi
    emit(f"Citations: {len(check['used_keys'])} sources used, {len(check['invalid_keys'])} invalid IDs, "
         f"{len(check['uncited_sentences'])} sentences without citations, {len(check['dropped_citations'])} wrong citations removed.")
    last = repo.latest_report(db, p.id)
    db.add(Report(project_id=p.id, title=p.title, content_markdown=md, validation_json=check,
                  version=(last.version + 1) if last else 1))
