"""Steps 5-6: retrieval and analysis (spec §3.6, §8). Every LLM call sees only retrieved evidence."""
import logging

from app.agents.lang_check import language_error
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents import prompt_builders as pb
from app.agents.schemas import CitedPoint, CompareOut, SummaryOut, SynthesisOut
from app.core.config import get_settings
from app.database.models import Analysis, DocumentChunk, ResearchProject, Source
from app.integrations.llm import get_llm
from app.rag.retriever import Evidence, as_context, retrieve

log = logging.getLogger(__name__)


def source_header(s: Source) -> str:
    return pb.source_header(s.cite_key, s.title, s.authors_json, s.publication_year, s.venue)


def _source_evidence(db: Session, p: ResearchProject, s: Source, k: int) -> list[Evidence]:
    """The abstract chunk(s) plus the PDF chunks most related to the research question."""
    rows = list(db.scalars(select(DocumentChunk).where(DocumentChunk.source_id == s.id,
                                                       DocumentChunk.document_id.is_(None))))
    ev = [Evidence(r.vector_id, s.cite_key, s.id, None, r.content, 1.0) for r in rows]
    has_pdf = db.scalar(select(DocumentChunk.id).where(DocumentChunk.source_id == s.id,
                                                       DocumentChunk.document_id.is_not(None)).limit(1))
    if has_pdf:
        q = f"{p.research_question} objective method data results limitations"
        ev += retrieve(p.id, q, k, source_ids=[s.id], min_score=0.0)
    return ev


def clean_points(points: list[CitedPoint], valid: set[str], dropped: list[dict]) -> list[dict]:
    """Keep only citation keys that exist among the given sources; remember what was removed."""
    out = []
    for pt in points:
        keys = [c.strip().strip("[]") for c in pt.citations]
        bad = [c for c in keys if c not in valid]
        if bad:
            dropped.append({"text": pt.text[:120], "invalid": bad})
        out.append({"text": pt.text.strip(), "citations": sorted({c for c in keys if c in valid}, key=lambda x: int(x[1:]))})
    return out


def summarize_sources(db: Session, p: ResearchProject, sources: list[Source], emit) -> list[dict]:
    s = get_settings()
    out = []
    for src in sources:
        ev = _source_evidence(db, p, src, s.retrieval_top_k)
        if not ev:
            continue
        emit(f"Summarizing {src.cite_key}: {src.title[:70]}")
        system = pb.SYSTEMS["summary"](p.language, src.cite_key)
        user = pb.summary(source_header(src), as_context(ev, s.max_context_chars), p.research_question)
        r = get_llm().structured(system, user, SummaryOut, max_tokens=1200,
                                 check=lambda o: language_error(o, p.language))
        valid_chunks = {e.chunk_id for e in ev}
        item = {"cite_key": src.cite_key, "source_id": src.id, **r.model_dump(),
                "evidence_chunks": [c for c in r.evidence_chunks if c in valid_chunks],
                "basis": "pdf+abstract" if any(e.page for e in ev) else "abstract"}
        db.add(Analysis(project_id=p.id, analysis_type="source_summary", content_json=item,
                        evidence_source_ids_json=[src.id]))
        out.append(item)
    return out


def compare(db: Session, p: ResearchProject, summaries: list[dict], emit) -> dict | None:
    if len(summaries) < 2:
        emit("At least 2 sources with content are needed for comparison.", level="warning")
        return None
    emit(f"Comparing {len(summaries)} sources.")
    system = pb.SYSTEMS["compare"](p.language)
    r = get_llm().structured(system, pb.compare(p.research_question, summaries), CompareOut, max_tokens=1800,
                               check=lambda o: language_error(o, p.language))
    valid = {x["cite_key"] for x in summaries}
    dropped: list[dict] = []
    item = {k: clean_points(getattr(r, k), valid, dropped) for k in ("similarities", "differences", "research_gaps")}
    item["dropped_citations"] = dropped
    item["table"] = [{k: x[k] for k in ("cite_key", "objective", "method", "data", "results", "limitations")}
                     for x in summaries]
    db.add(Analysis(project_id=p.id, analysis_type="comparison", content_json=item,
                    evidence_source_ids_json=[x["source_id"] for x in summaries]))
    return item


def synthesize(db: Session, p: ResearchProject, sub_questions: list[str], source_ids: list[int], emit) -> list[dict]:
    s = get_settings()
    system = pb.SYSTEMS["synthesis"](p.language)
    out = []
    for i, q in enumerate(sub_questions, 1):
        emit(f"Synthesizing sub-question {i}/{len(sub_questions)}.")
        ev = retrieve(p.id, q, s.retrieval_top_k, source_ids=source_ids)
        if not ev:
            item = {"question": q, "status": "insufficient", "paragraphs": [], "evidence": [],
                    "uncertainty": "no_evidence_retrieved", "dropped_citations": []}
        else:
            r = get_llm().structured(system, pb.synthesis(q, as_context(ev, s.max_context_chars)),
                                     SynthesisOut, max_tokens=1200,
                                     check=lambda o: language_error(o, p.language))
            valid = {e.cite_key for e in ev}
            dropped: list[dict] = []
            item = {"question": q, "status": r.status, "paragraphs": clean_points(r.paragraphs, valid, dropped),
                    "uncertainty": r.uncertainty, "dropped_citations": dropped,
                    "evidence": [{"chunk_id": e.chunk_id, "cite_key": e.cite_key, "page": e.page,
                                  "score": e.score, "text": e.text[:600]} for e in ev]}
        db.add(Analysis(project_id=p.id, analysis_type="synthesis", content_json=item,
                        evidence_source_ids_json=sorted({e["cite_key"] for e in item["evidence"]})))
        out.append(item)
    return out
