"""DOI existence check through the doi.org Handle API (covers DataCite DOIs such as arXiv's 10.48550,
which Crossref does not hold). Docs: https://www.doi.org/the-identifier/resources/factsheets/doi-resolution-documentation"""
from urllib.parse import quote

import httpx


def doi_resolves(doi: str, client: httpx.Client | None = None, timeout: float = 15.0) -> bool | None:
    """True if the DOI is registered, False if not, None if the check itself failed."""
    c = client or httpx.Client(timeout=timeout)
    try:
        r = c.get(f"https://doi.org/api/handles/{quote(doi, safe='/')}")
        if r.status_code == 404:
            return False
        if r.status_code != 200:
            return None
        return r.json().get("responseCode") == 1
    except (httpx.HTTPError, ValueError):
        return None
