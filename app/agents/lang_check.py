"""Deterministic check that LLM prose is in the requested report language.

Sources are mostly English, so models tend to drift into English when asked for Vietnamese or Korean. The check
works on the model's own prose fields only (titles, keys and technical terms are allowed in English)."""
import re

_VI = re.compile(r"[ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹáàãéèíìóòõúùýĂÂĐÊÔƠƯ]")
_HANGUL = re.compile(r"[가-힣]")
_LETTER = re.compile(r"[^\W\d_]")
_KEY = re.compile(r"\b[SC]\d+\b")

NAMES = {"vi": "Vietnamese", "en": "English", "ko": "Korean"}


def detect(text: str) -> str | None:
    """'vi' | 'ko' | 'en', or None when there is too little text to judge."""
    text = _KEY.sub(" ", text)
    letters = _LETTER.findall(text)
    if len(letters) < 40:
        return None
    hangul = len(_HANGUL.findall(text))
    if hangul / len(letters) > 0.25:
        return "ko"
    words = re.findall(r"[^\W\d_]+", text)
    vi_words = sum(1 for w in words if _VI.search(w))
    if words and vi_words / len(words) > 0.15:
        return "vi"
    return "en"


def prose(obj) -> str:
    """Concatenate the human-readable text of a task output (dict/list/str)."""
    skip = {"citations", "evidence_chunks", "key", "relevance", "verdict", "status", "search_queries", "keywords",
            "year_from", "cite_key"}
    if hasattr(obj, "model_dump"):          # pydantic output objects
        obj = obj.model_dump()
    if isinstance(obj, str):
        return obj
    if isinstance(obj, dict):
        return "\n".join(prose(v) for k, v in obj.items() if k not in skip)
    if isinstance(obj, list):
        return "\n".join(prose(v) for v in obj)
    return ""


def language_error(obj, lang: str) -> str | None:
    """None if the prose is in `lang` (or too short to judge), else a feedback message for a retry."""
    got = detect(prose(obj))
    if got is None or got == lang:
        return None
    return (f"the text fields are written in {NAMES[got]}, but they must be written in {NAMES[lang]} "
            f"(keep paper titles, source keys and technical terms as they are)")
