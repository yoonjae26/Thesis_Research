"""Crossref REST API: search and DOI verification. Docs: https://api.crossref.org/swagger-ui/index.html"""
from urllib.parse import quote

from app.integrations.scholarly.base import PaperRecord, SearchProvider, normalize_doi

SELECT = "DOI,title,author,issued,container-title,abstract,URL,type"


class CrossrefProvider(SearchProvider):
    name = "crossref"
    URL = "https://api.crossref.org/works"

    def __init__(self, *a, mailto: str = "", **kw):
        super().__init__(*a, **kw)
        self.mailto = mailto

    def _params(self, **p):
        if self.mailto:
            p["mailto"] = self.mailto
        return p

    def search(self, query, limit, year_from=None):
        p = self._params(**{"query.bibliographic": query, "rows": min(max(limit, 1), 50), "select": SELECT})
        if year_from:
            p["filter"] = f"from-pub-date:{year_from}"
        data = self._get(self.URL, p)
        items = (data.get("message") or {}).get("items", [])
        return [self.to_record(i) for i in items if i.get("title")]

    def lookup_doi(self, doi: str) -> PaperRecord | None:
        """Real metadata for a DOI, or None when Crossref does not know it."""
        d = normalize_doi(doi)
        if not d:
            return None
        data = self._get(f"{self.URL}/{quote(d, safe='/')}", self._params())
        msg = data.get("message")
        return self.to_record(msg) if msg and msg.get("title") else None

    @staticmethod
    def to_record(i: dict) -> PaperRecord:
        parts = ((i.get("issued") or {}).get("date-parts") or [[None]])[0]
        authors = [" ".join(x for x in (a.get("given"), a.get("family")) if x) or a.get("name", "")
                   for a in i.get("author", [])]
        return PaperRecord(
            provider="crossref", external_id=i.get("DOI", ""), title=(i.get("title") or [""])[0],
            authors=[a for a in authors if a], abstract=i.get("abstract"),
            year=parts[0] if parts and isinstance(parts[0], int) else None,
            venue=(i.get("container-title") or [None])[0], doi=i.get("DOI"), url=i.get("URL"),
        ).finalize()
