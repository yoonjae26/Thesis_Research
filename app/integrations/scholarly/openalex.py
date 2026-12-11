"""OpenAlex works search. Docs: https://docs.openalex.org/api-entities/works/search-works"""
from app.integrations.scholarly.base import PaperRecord, SearchProvider

FIELDS = "id,doi,display_name,publication_year,authorships,abstract_inverted_index,primary_location,type"


def rebuild_abstract(inv: dict | None) -> str | None:
    """OpenAlex stores abstracts as an inverted index {word: [positions]}."""
    if not inv:
        return None
    pos = [(i, w) for w, idx in inv.items() for i in idx]
    return " ".join(w for _, w in sorted(pos))


class OpenAlexProvider(SearchProvider):
    name = "openalex"
    URL = "https://api.openalex.org/works"

    def __init__(self, *a, api_key: str = "", mailto: str = "", **kw):
        super().__init__(*a, **kw)
        self.api_key, self.mailto = api_key, mailto

    def search(self, query, limit, year_from=None):
        params = {"search": query, "per-page": min(max(limit, 1), 50), "select": FIELDS}
        if year_from:
            params["filter"] = f"from_publication_date:{year_from}-01-01"
        if self.api_key:
            params["api_key"] = self.api_key
        if self.mailto:
            params["mailto"] = self.mailto
        data = self._get(self.URL, params)
        return [self.to_record(w) for w in data.get("results", []) if w.get("display_name")]

    @staticmethod
    def to_record(w: dict) -> PaperRecord:
        loc = w.get("primary_location") or {}
        src = loc.get("source") or {}
        return PaperRecord(
            provider="openalex", external_id=w.get("id", ""), title=w["display_name"],
            authors=[a["author"]["display_name"] for a in w.get("authorships", []) if a.get("author", {}).get("display_name")],
            abstract=rebuild_abstract(w.get("abstract_inverted_index")), year=w.get("publication_year"),
            venue=src.get("display_name"), doi=w.get("doi"), url=loc.get("landing_page_url") or w.get("doi"),
        ).finalize()
