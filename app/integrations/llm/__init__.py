from app.core.config import get_settings
from app.integrations.llm.base import LLMProvider

_override: LLMProvider | None = None


def get_llm() -> LLMProvider:
    if _override is not None:
        return _override
    from app.integrations.llm.openai_compat import OpenAICompatProvider
    return OpenAICompatProvider(get_settings())


def set_llm_override(p: LLMProvider | None) -> None:
    """Unit tests only: inject a scripted provider."""
    global _override
    _override = p
