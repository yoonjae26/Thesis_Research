"""Step 7: citation validation (spec §3.7, §8). Deterministic checks first, then a bounded LLM support check."""
import re

from sqlalchemy.orm import Session

from app.agents import prompt_builders as pb
from app.agents.schemas import CheckOut
from app.core.exceptions import AppError
from app.database.models import ResearchProject, Source
from app.integrations.llm import get_llm
from app.integrations.scholarly import get_provider
from app.integrations.scholarly.base import norm_title
from app.integrations.scholarly.doi import doi_resolves
from app.rag.retriever import as_context, retrieve

CITE = re.compile(r"\[(S\d+(?:\s*[,;]\s*S\d+)*)\]")
SENT = re.compile(r"(?<=[.!?。])\s+")
# sections whose sentences are claims about the literature and therefore need a citation
CLAIM_SECTIONS = {"executive_summary", "overview", "discussion", "synthesis", "conclusion"}


def keys_in(text: str) -> list[str]:
    return [k.strip() for m in CITE.finditer(text) for k in re.split(r"[,;]", m.group(1))]


def verify_dois(db: Session, sources: list[Source], emit) -> dict:
    """Check each DOI against Crossref; mark verified / doi_not_found. Metadata is never invented."""
    cr = get_provider("crossref")
    res = {"verified": [], "not_found": [], "no_doi": [], "errors": []}
    for s in sources:
        if s.source_type == "upload":
            continue
        if not s.doi:
            res["no_doi"].append(s.cite_key)
            s.verification_status = "provider_metadata"
            continue
        try:
            rec = cr.lookup_doi(s.doi)
        except AppError as e:
            res["errors"].append(f"{s.cite_key}: {e.message}")
            continue
        if rec and (norm_title(rec.title)[:40] == norm_title(s.title)[:40] or s.provider == "crossref"):
            s.verification_status = "verified"
            res["verified"].append(s.cite_key)
        elif rec:
            s.verification_status = "doi_mismatch"
            res["not_found"].append(s.cite_key)
        else:
            # not a Crossref DOI (e.g. DataCite/arXiv): check that it is registered at doi.org
            ok = doi_resolves(s.doi)
            if ok:
                s.verification_status = "verified"       # DOI registered; metadata came from the provider
                res["verified"].append(s.cite_key)
            elif ok is None:
                res["errors"].append(f"{s.cite_key}: doi.org did not respond")
            else:
                s.verification_status = "doi_not_found"
                res["not_found"].append(s.cite_key)
    emit(f"DOIs checked with Crossref: {len(res['verified'])} matched, {len(res['not_found'])} not matched, "
         f"{len(res['no_doi'])} without DOI.")
    return res


def validate_markdown(sections: dict[str, str], sources: dict[str, Source]) -> dict:
    """sections: {section_id: markdown}. Returns invalid keys, unselected keys and uncited claim sentences."""
    invalid, unselected, uncited, used = set(), set(), [], set()
    for sid, md in sections.items():
        for k in keys_in(md):
            used.add(k)
            if k not in sources:
                invalid.add(k)
            elif not sources[k].selected:
                unselected.add(k)
        if sid in CLAIM_SECTIONS:
            # spec §2.2: every synthesised paragraph carries at least one citation ID
            for para in re.split(r"\n\s*\n|\n(?=- )", md):
                para = para.strip()
                if not para or para.startswith(("#", "|", ">", "_", "**")) or len(para) < 60:
                    continue
                if not CITE.search(para) and not _is_meta(para):
                    uncited.append({"section": sid, "sentence": para[:200]})
    unverified = sorted(k for k in used if k in sources and sources[k].verification_status not in ("verified", "user_upload"))
    return {"used_keys": sorted(used, key=lambda x: int(x[1:])), "invalid_keys": sorted(invalid),
            "unselected_keys": sorted(unselected), "uncited_sentences": uncited, "unverified_keys": unverified}


def _is_meta(sent: str) -> bool:
    """Sentences that state missing evidence or are the agent's own framing need no citation."""
    s = sent.lower()
    return any(w in s for w in ("không tìm thấy bằng chứng", "no evidence", "증거를 찾", "chưa xác minh", "not verified",
                                "nhận định của agent", "agent's interpretation", "에이전트의 해석"))


def _check_one(project: ResearchProject, text: str, citations: list[str], source_ids: list[int]) -> tuple[str, str, list]:
    ev = retrieve(project.id, text, 4, source_ids=source_ids or None, min_score=0.0)
    if not ev:
        return "not_supported", "no evidence text indexed for the cited sources", []
    r = get_llm().structured(pb.SYSTEMS["check"](project.language), pb.check(text, as_context(ev, 5000)), CheckOut,
                             max_tokens=300)
    return r.verdict, r.reason, ev


def support_checks(project: ResearchProject, claims: list[dict], max_checks: int, emit,
                   revise: bool = False) -> list[dict]:
    """claims: [{text, citations, source_ids, ref?}]. Re-retrieve evidence from the cited sources and ask whether it
    supports the text. With revise=True a claim judged not_supported is rewritten once from that evidence and checked
    again; the claim dict is updated in place (text/citations) so the caller can rebuild the report from it."""
    out = []
    for c in claims[:max_checks]:
        if not c["citations"]:
            continue
        verdict, reason, ev = _check_one(project, c["text"], c["citations"], c.get("source_ids") or [])
        row = {"text": c["text"], "citations": list(c["citations"]), "verdict": verdict, "reason": reason}
        if revise and verdict == "not_supported" and ev:
            from app.agents.lang_check import language_error
            from app.agents.schemas import CitedPoint
            valid = set(c["citations"])
            try:
                r = get_llm().structured(pb.SYSTEMS["revise"](project.language),
                                         pb.revise(c["text"], reason, as_context(ev, 5000)), CitedPoint,
                                         max_tokens=700, check=lambda o: language_error(o, project.language))
                keys = [k for k in r.citations if k in valid]
            except AppError:
                r, keys = None, []
            if r is not None and r.text.strip() and keys:
                v2, reason2, _ = _check_one(project, r.text, keys, c.get("source_ids") or [])
                row.update(original=c["text"], text=r.text, citations=keys, verdict=v2, reason=reason2, revised=True)
                c["text"], c["citations"] = r.text, keys
            elif r is not None and not r.text.strip():
                row.update(original=c["text"], text="", verdict="removed", revised=True,
                           reason="evidence supports nothing in this paragraph; removed from the report")
                c["text"], c["citations"] = "", []
        out.append(row)
    if out:
        ok = sum(1 for x in out if x["verdict"] == "supported")
        rev = sum(1 for x in out if x.get("revised"))
        emit(f"Evidence support check: {ok}/{len(out)} claims fully supported by sources."
             + (f" {rev} paragraphs were rewritten to match the evidence." if rev else ""))
    return out
