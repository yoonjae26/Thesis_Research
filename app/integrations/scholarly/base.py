"""Scholarly search adapters share one normalised record type (spec §3.3)."""
import html
import logging
import re
import time
import unicodedata
from abc import ABC, abstractmethod

import httpx
from pydantic import BaseModel, Field

from app.core.exceptions import ProviderError

log = logging.getLogger(__name__)


class PaperRecord(BaseModel):
    provider: str
    external_id: str = ""
    title: str
    authors: list[str] = Field(default_factory=list)
    abstract: str | None = None
    year: int | None = None
    venue: str | None = None
    doi: str | None = None
    url: str | None = None
    missing_fields: list[str] = Field(default_factory=list)

    def finalize(self) -> "PaperRecord":
        self.doi = normalize_doi(self.doi)
        if not self.url and self.doi:
            self.url = f"https://doi.org/{self.doi}"
        self.abstract = clean_abstract(self.abstract)
        self.missing_fields = [f for f in ("authors", "abstract", "year", "venue", "doi", "url")
                               if not getattr(self, f)]
        return self


class SearchProvider(ABC):
    name = "base"

    def __init__(self, timeout: float = 20.0, retries: int = 2, client: httpx.Client | None = None):
        self.retries = retries
        self.client = client or httpx.Client(timeout=timeout, headers={"User-Agent": "ai-research-agent/1.0"})

    @abstractmethod
    def search(self, query: str, limit: int, year_from: int | None = None) -> list[PaperRecord]:
        ...

    def _get(self, url: str, params: dict) -> dict:
        err = ""
        for attempt in range(self.retries + 1):
            try:
                r = self.client.get(url, params=params)
                if r.status_code == 404:
                    return {}
                if r.status_code in (429, 500, 502, 503, 504):
                    err = f"HTTP {r.status_code}"
                elif r.status_code >= 400:
                    raise ProviderError(f"{self.name}: request rejected (HTTP {r.status_code}).")
                else:
                    return r.json()
            except httpx.TimeoutException:
                err = "timeout"
            except httpx.TransportError as e:
                err = type(e).__name__
            log.warning("%s request failed (%s), attempt %d", self.name, err, attempt + 1)
            if attempt < self.retries:
                time.sleep(min(2 ** attempt, 6))
        raise ProviderError(f"{self.name}: unreachable after {self.retries + 1} attempts ({err}).")


def normalize_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    d = doi.strip().lower()
    d = re.sub(r"^(https?://)?(dx\.)?doi\.org/", "", d)
    d = d.removeprefix("doi:").strip()
    return d if d.startswith("10.") else None


def clean_abstract(a: str | None) -> str | None:
    if not a:
        return None
    a = re.sub(r"<[^>]+>", " ", a)              # JATS / HTML tags from Crossref
    a = html.unescape(re.sub(r"\s+", " ", a)).strip()
    a = re.sub(r"^(abstract)[:.\s]+", "", a, flags=re.I)
    return a or None


def norm_title(t: str) -> str:
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def merge(a: PaperRecord, b: PaperRecord) -> PaperRecord:
    """Keep `a`, fill its gaps from `b` (both are real records of the same work)."""
    for f in ("abstract", "year", "venue", "doi", "url"):
        if not getattr(a, f) and getattr(b, f):
            setattr(a, f, getattr(b, f))
    if not a.authors and b.authors:
        a.authors = b.authors
    return a.finalize()


def dedupe(records: list[PaperRecord]) -> list[PaperRecord]:
    """DOI first, then normalised title (spec §3.3)."""
    out: list[PaperRecord] = []
    by_doi: dict[str, PaperRecord] = {}
    by_title: dict[str, PaperRecord] = {}
    for r in records:
        r.finalize()
        hit = (by_doi.get(r.doi) if r.doi else None) or by_title.get(norm_title(r.title))
        if hit:
            merge(hit, r)
            if hit.doi:
                by_doi[hit.doi] = hit
            continue
        out.append(r)
        if r.doi:
            by_doi[r.doi] = r
        by_title[norm_title(r.title)] = r
    return out
