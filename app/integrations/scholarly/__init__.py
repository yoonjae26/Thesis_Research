from app.core.config import get_settings
from app.integrations.scholarly.arxiv import ArxivProvider
from app.integrations.scholarly.base import SearchProvider
from app.integrations.scholarly.crossref import CrossrefProvider
from app.integrations.scholarly.openalex import OpenAlexProvider

AVAILABLE = ("openalex", "crossref", "arxiv")
_overrides: dict[str, SearchProvider] = {}


def get_provider(name: str) -> SearchProvider:
    if name in _overrides:
        return _overrides[name]
    s = get_settings()
    kw = dict(timeout=s.search_timeout_s, retries=s.search_max_retries)
    if name == "openalex":
        return OpenAlexProvider(api_key=s.openalex_api_key, mailto=s.openalex_mailto, **kw)
    if name == "crossref":
        return CrossrefProvider(mailto=s.crossref_mailto, **kw)
    if name == "arxiv":
        return ArxivProvider(**kw)
    raise ValueError(f"unknown provider {name}")


def set_provider_override(name: str, p: SearchProvider | None) -> None:
    """Unit tests only."""
    if p is None:
        _overrides.pop(name, None)
    else:
        _overrides[name] = p
