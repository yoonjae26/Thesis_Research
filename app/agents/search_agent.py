"""Step 3: discovery. Real API results only; nothing is generated here (spec §3.3, §8)."""
import logging

from app.agents.lang_check import language_error
from sqlalchemy.orm import Session

from app.agents import prompt_builders as pb
from app.agents.schemas import ScreenOut
from app.core.config import get_settings
from app.core.exceptions import AppError, ProviderError
from app.integrations.llm import get_llm
from app.database.models import ResearchProject, Source
from app.database.repositories import sources as source_repo
from app.integrations.scholarly import AVAILABLE, get_provider
from app.integrations.scholarly.base import PaperRecord, dedupe, norm_title

log = logging.getLogger(__name__)


def _rank(r: PaperRecord, terms: set[str]) -> float:
    text = f"{r.title} {r.abstract or ''}".lower()
    hit = sum(1 for t in terms if t in text) / max(1, len(terms))
    return hit + (0.3 if r.abstract else 0) + (0.1 if r.doi else 0)


def discover(db: Session, p: ResearchProject, plan: dict, emit) -> dict:
    s = get_settings()
    providers = [x for x in (p.providers or AVAILABLE) if x in AVAILABLE] or ["openalex"]
    queries = plan.get("search_queries", [])[: s.max_queries_per_run]
    year_from = plan.get("year_from")
    records, log_rows, errors = [], [], []
    for prov in providers:
        adapter = get_provider(prov)
        for q in queries:
            try:
                got = adapter.search(q, s.max_results_per_query, year_from)
                records += got
                log_rows.append({"provider": prov, "query": q, "results": len(got)})
                emit(f"{prov}: “{q}” → {len(got)} results")
            except ProviderError as e:
                errors.append(e.message)
                log_rows.append({"provider": prov, "query": q, "results": 0, "error": e.message})
                emit(e.message, level="warning")
    if not records and errors:
        raise ProviderError("All search providers failed: " + "; ".join(errors[:3]))

    unique = dedupe(records)
    terms = {t.lower() for t in plan.get("keywords", {}).get("main", []) + queries for t in t.split() if len(t) > 3}
    unique.sort(key=lambda r: -_rank(r, terms))

    existing = source_repo.list_for(db, p.id)
    have_doi = {x.doi for x in existing if x.doi}
    have_title = {norm_title(x.title) for x in existing}
    room = max(0, min(p.max_sources, s.max_sources_per_project) - len([x for x in existing if x.source_type != "upload"]))
    fresh = [r for r in unique if not ((r.doi and r.doi in have_doi) or norm_title(r.title) in have_title)]
    if year_from:
        fresh = [r for r in fresh if not r.year or r.year >= year_from]
    candidates = fresh[: min(len(fresh), max(room * 2, room + 4), 24)]
    if room and candidates:
        emit(f"Screening {len(candidates)} candidates against the inclusion criteria.")
        decisions = screen(p, plan, candidates)
    else:
        decisions = {}
    order = {"high": 0, "medium": 1, "low": 2, None: 1}
    candidates.sort(key=lambda r: order[decisions.get(id(r), (None, ""))[0]])
    added = excluded = 0
    for r in candidates:
        rel, reason = decisions.get(id(r), (None, ""))
        keep = rel != "low"
        if keep and added >= room:
            continue
        if not keep and excluded >= 5:        # show a few excluded ones so the user can override
            continue
        db.add(Source(project_id=p.id, cite_key=source_repo.next_cite_key(db, p.id), provider=r.provider,
                      external_id=r.external_id, title=r.title, authors_json=r.authors, abstract=r.abstract,
                      publication_year=r.year, venue=r.venue, doi=r.doi, url=r.url, source_type="paper",
                      verification_status="provider_metadata", missing_fields=r.missing_fields,
                      selected=keep, relevance=rel, relevance_reason=reason or None))
        db.flush()
        added += keep
        excluded += not keep
    return {"queries": log_rows, "found": len(records), "unique": len(unique), "screened": len(candidates),
            "added": added, "excluded": excluded, "errors": errors, "providers": providers, "year_from": year_from}


def screen(p: ResearchProject, plan: dict, recs: list[PaperRecord]) -> dict[int, tuple[str, str]]:
    """LLM relevance screening on title + abstract, in small batches. A failed batch leaves its papers unscreened."""
    out: dict[int, tuple[str, str]] = {}
    system = pb.SYSTEMS["screen"](p.language)
    for i in range(0, len(recs), 8):
        batch = recs[i:i + 8]
        keys = {f"C{i + j + 1}": r for j, r in enumerate(batch)}
        user = pb.screen(p.research_question, p.scope, plan.get("inclusion_criteria", []),
                         plan.get("exclusion_criteria", []), [(k, r.title, r.year, r.abstract) for k, r in keys.items()])
        try:
            res = get_llm().structured(system, user, ScreenOut, max_tokens=1200,
                                       check=lambda o: language_error(o, p.language))
        except AppError as e:
            log.warning("screening batch failed: %s", e.message)
            continue
        for d in res.decisions:
            if d.key in keys:
                out[id(keys[d.key])] = (d.relevance, d.reason)
    return out
