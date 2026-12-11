"""arXiv API search (Atom feed). Docs: https://info.arxiv.org/help/api/user-manual.html
arXiv asks for at most one request every 3 seconds; the adapter enforces that."""
import re
import threading
import time
import xml.etree.ElementTree as ET

from app.core.exceptions import ProviderError
from app.integrations.scholarly.base import PaperRecord, SearchProvider

NS = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
_lock = threading.Lock()
_last = [0.0]


class ArxivProvider(SearchProvider):
    name = "arxiv"
    URL = "https://export.arxiv.org/api/query"

    def search(self, query, limit, year_from=None):
        words = [w for w in re.findall(r"[\w-]+", query) if len(w) > 2][:8]
        if not words:
            return []
        with _lock:                                   # polite rate limit shared by all threads
            wait = 3.0 - (time.time() - _last[0])
            if wait > 0:
                time.sleep(wait)
            _last[0] = time.time()
        params = {"search_query": " AND ".join(f"all:{w}" for w in words), "start": 0,
                  "max_results": min(max(limit * 2 if year_from else limit, 1), 50), "sortBy": "relevance"}
        text = self._get_text(self.URL, params)
        recs = [r for r in self.parse(text) if not year_from or (r.year and r.year >= year_from)]
        return recs[:limit]

    def _get_text(self, url, params) -> str:
        err = ""
        for attempt in range(self.retries + 1):
            try:
                r = self.client.get(url, params=params)
                if r.status_code == 200:
                    return r.text
                err = f"HTTP {r.status_code}"
            except Exception as e:  # noqa: BLE001
                err = type(e).__name__
            time.sleep(3 * (attempt + 1))
        raise ProviderError(f"arxiv: unreachable after {self.retries + 1} attempts ({err}).")

    @staticmethod
    def parse(xml_text: str) -> list[PaperRecord]:
        root = ET.fromstring(xml_text)
        out = []
        for e in root.findall("a:entry", NS):
            aid = (e.findtext("a:id", "", NS) or "").rsplit("/abs/", 1)[-1]
            base_id = re.sub(r"v\d+$", "", aid)
            title = re.sub(r"\s+", " ", e.findtext("a:title", "", NS)).strip()
            if not title or not base_id:
                continue
            doi = e.findtext("arxiv:doi", None, NS) or f"10.48550/arXiv.{base_id}"   # arXiv's own DataCite DOI
            pub = e.findtext("a:published", "", NS)
            venue = e.findtext("arxiv:journal_ref", None, NS) or "arXiv"
            out.append(PaperRecord(
                provider="arxiv", external_id=base_id, title=title,
                authors=[a.findtext("a:name", "", NS) for a in e.findall("a:author", NS)],
                abstract=re.sub(r"\s+", " ", e.findtext("a:summary", "", NS)).strip() or None,
                year=int(pub[:4]) if pub[:4].isdigit() else None, venue=venue, doi=doi,
                url=f"https://arxiv.org/abs/{base_id}").finalize())
        return out
