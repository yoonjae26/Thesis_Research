import json
from pathlib import Path

from app.integrations.scholarly.base import PaperRecord, clean_abstract, dedupe, normalize_doi
from app.integrations.scholarly.crossref import CrossrefProvider
from app.integrations.scholarly.openalex import OpenAlexProvider, rebuild_abstract

FIX = Path(__file__).parents[1] / "fixtures"


def test_openalex_record_from_real_response_shape():
    w = json.loads((FIX / "openalex_work.json").read_text(encoding="utf-8"))
    r = OpenAlexProvider.to_record(w)
    assert r.title == "AI Research Agents Narrow Scientific Exploration"
    assert r.doi == "10.48550/arxiv.2605.27905"
    assert r.authors == ["Yixuan Tang", "Yi Yang"]
    assert r.abstract.startswith("AI research agents now support")
    assert r.year == 2026 and "abstract" not in r.missing_fields


def test_crossref_record_from_real_response_shape():
    i = json.loads((FIX / "crossref_item.json").read_text(encoding="utf-8"))
    r = CrossrefProvider.to_record(i)
    assert r.doi == "10.61700/jbn2c5tcpv93w2419"
    assert r.authors == ["Renan Maestri"]
    assert "<jats:p>" not in r.abstract
    assert r.year == 2026 and r.venue is None and "venue" in r.missing_fields


def test_rebuild_abstract_orders_words():
    assert rebuild_abstract({"world": [1], "hello": [0], "again": [2]}) == "hello world again"
    assert rebuild_abstract(None) is None


def test_normalize_doi_variants():
    assert normalize_doi("https://doi.org/10.1/ABC") == "10.1/abc"
    assert normalize_doi("doi:10.5/x") == "10.5/x"
    assert normalize_doi("not a doi") is None
    assert clean_abstract("<jats:p>Abstract: Hello &amp; bye</jats:p>") == "Hello & bye"


def test_dedupe_by_doi_then_title_and_merge_missing_fields():
    a = PaperRecord(provider="openalex", title="Agents for Science!", doi="10.1/a", abstract=None)
    b = PaperRecord(provider="crossref", title="Agents for science", doi="https://doi.org/10.1/A", abstract="text")
    c = PaperRecord(provider="crossref", title="AGENTS FOR SCIENCE", doi=None, venue="V")
    d = PaperRecord(provider="openalex", title="Something else")
    out = dedupe([a, b, c, d])
    assert len(out) == 2
    assert out[0].abstract == "text" and out[0].venue == "V" and out[0].doi == "10.1/a"


def test_arxiv_atom_parsing():
    from app.integrations.scholarly.arxiv import ArxivProvider
    xml = (FIX / "arxiv_feed.xml").read_text(encoding="utf-8")
    recs = ArxivProvider.parse(xml)
    assert recs and all(r.doi.startswith("10.48550/arxiv.") or r.provider == "arxiv" for r in recs)
    assert all(r.url.startswith("https://arxiv.org/abs/") and r.abstract and r.year for r in recs)
