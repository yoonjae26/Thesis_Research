"""Test fixtures. Mocks live ONLY here (spec §15): a scripted LLM, fake search providers and a hashing embedder."""
import hashlib
import json
import math
import re

import pymupdf
import pytest

from app.integrations.llm.base import LLMProvider
from app.integrations.scholarly.base import PaperRecord, SearchProvider


class FakeLLM(LLMProvider):
    name, model = "fake", "fake"

    def __init__(self, fail_with: Exception | None = None, bad_json_times: int = 0, cite: str | None = None):
        self.calls: list[str] = []
        self.fail_with, self.bad_json_times, self.cite = fail_with, bad_json_times, cite

    def chat(self, system, user, *, json_schema=None, max_tokens=None, temperature=None):
        title = (json_schema or {}).get("title", "")
        self.calls.append(title)
        if self.fail_with:
            raise self.fail_with
        if self.bad_json_times > 0:
            self.bad_json_times -= 1
            return "sorry, not json"
        keys = re.findall(r'key="(S\d+|C\d+)"', user) or ["S1"]
        k = self.cite or keys[0]
        pt = lambda t: {"text": t, "citations": [k]}  # noqa: E731
        out = {
            "PlanOut": {"request_summary": "Summary", "sub_questions": ["How do agents help?", "What are limits?"],
                        "keywords": {"main": ["llm agents"], "related": []},
                        "search_queries": ["llm research agents", "agent literature review", "x", "y", "z"],
                        "inclusion_criteria": ["2023+"], "exclusion_criteria": [], "outline": ["Intro"], "year_from": None},
            "ScreenOut": {"decisions": [{"key": c, "relevance": "low" if i == 0 else "high", "reason": "r"}
                                        for i, c in enumerate(dict.fromkeys(re.findall(r'key="(C\d+)"', user)))]},
            "SummaryOut": {"summary": "The paper studies agents.", "objective": "obj", "method": "", "data": "",
                           "results": "res", "limitations": "", "evidence_chunks": ["bogus-chunk"]},
            "CompareOut": {"similarities": [pt("Both study agents."), {"text": "Fake", "citations": ["S99"]}],
                           "differences": [pt("Different domains.")], "research_gaps": []},
            "SynthesisOut": {"status": "supported", "paragraphs": [pt("Agents help with literature search.")],
                             "uncertainty": ""},
            "ReportOut": {k2: [pt(f"{k2} paragraph about agents supporting literature review tasks in research.")]
                          for k2 in ("executive_summary", "background", "discussion", "limitations", "conclusion",
                                     "future_directions")},
            "CheckOut": {"verdict": "supported", "reason": "ok"},
            "DisplayOut": {lg: {"title": f"{lg} title", "research_question": f"{lg} question"} for lg in ("en", "ko", "vi")},
        }.get(title, {})
        return json.dumps(out)


def paper(i: int, **kw) -> PaperRecord:
    base = dict(provider="openalex", external_id=f"W{i}", title=f"LLM agents for research paper {i}",
                authors=[f"Author {i}"], abstract=f"We study large language model agents for literature review number {i}. "
                * 3, year=2024, venue="Venue", doi=f"10.1234/test.{i}")
    base.update(kw)
    return PaperRecord(**base).finalize()


class FakeSearch(SearchProvider):
    def __init__(self, name: str, records: list[PaperRecord] | None = None, error: Exception | None = None):
        self.name, self.records, self.error, self.retries = name, records or [], error, 0

    def search(self, query, limit, year_from=None):
        if self.error:
            raise self.error
        return self.records[:limit]

    def lookup_doi(self, doi):
        return next((r for r in self.records if r.doi == doi), None)


class HashEmbedder:
    """Deterministic bag-of-words embedding: similar texts share dimensions."""
    dim = 256

    def _v(self, text):
        v = [0.0] * self.dim
        for w in re.findall(r"\w+", text.lower()):
            v[int(hashlib.md5(w.encode()).hexdigest(), 16) % self.dim] += 1
        n = math.sqrt(sum(x * x for x in v)) or 1
        return [x / n for x in v]

    def embed_documents(self, texts):
        return [self._v(t) for t in texts]

    def embed_query(self, text):
        return self._v(text)


def make_pdf(path, pages: list[str] | None = None, blank: bool = False):
    doc = pymupdf.open()
    for t in (pages or ["page"]):
        pg = doc.new_page()
        if not blank:
            pg.insert_text((72, 72), t, fontsize=10)
    doc.set_metadata({"title": "Uploaded study on agents", "author": "Jane Roe"})
    doc.save(str(path))
    return path


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """Fresh database, vector store and folders per test; all external services replaced by fakes."""
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 't.db').as_posix()}")
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "up"))
    monkeypatch.setenv("VECTOR_DIR", str(tmp_path / "vec"))
    monkeypatch.setenv("EXPORT_DIR", str(tmp_path / "exp"))
    monkeypatch.setenv("LLM_BASE_URL", "http://fake")
    from app.core import config
    config.get_settings.cache_clear()
    from app.database import session
    session.reset_engine()
    from app.database.models import Base
    Base.metadata.create_all(session.engine())
    from app.integrations import llm, scholarly
    from app.integrations.scholarly import doi as doi_mod
    from app.rag import embeddings, vector_store
    fake = FakeLLM()
    llm.set_llm_override(fake)
    recs = [paper(i) for i in range(1, 8)]
    scholarly.set_provider_override("openalex", FakeSearch("openalex", recs))
    scholarly.set_provider_override("crossref", FakeSearch("crossref", recs[:2]))
    scholarly.set_provider_override("arxiv", FakeSearch("arxiv", []))
    monkeypatch.setattr("app.agents.citation_agent.doi_resolves", lambda d: True)
    embeddings.set_embedder_override(HashEmbedder())
    vector_store.set_store(None)
    yield {"llm": fake, "tmp": tmp_path, "records": recs}
    llm.set_llm_override(None)
    for n in ("openalex", "crossref", "arxiv"):
        scholarly.set_provider_override(n, None)
    embeddings.set_embedder_override(None)
    vector_store.set_store(None)
    session.reset_engine()
    config.get_settings.cache_clear()
    _ = doi_mod


@pytest.fixture()
def client(env):
    from fastapi.testclient import TestClient

    from app.main import app
    return TestClient(app, raise_server_exceptions=False)
