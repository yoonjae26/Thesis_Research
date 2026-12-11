"""Display translations of a project's title and research question, so the dashboard can show every session in the
interface language (en / ko / vi). Best effort: a failure only leaves the original text on screen."""
import logging
import threading

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.agents.lang_check import language_error
from app.database.models import ResearchProject
from app.database.session import session_scope
from app.integrations.llm import get_llm

log = logging.getLogger(__name__)
LANGS = ("en", "ko", "vi")

SYSTEM = ("You translate the title, research question and scope of a literature review into English, Korean and Vietnamese. "
          "Keep the meaning exact; keep technical terms, acronyms and model names (LLM, RAG, AI Agent) as they are. "
          "Write natural, fluent titles a researcher would use in each language, not word-for-word renderings. "
          "Use the standard academic terms, e.g. hallucination = 환각 (ko) = ảo giác (vi); large language model = "
          "대규모 언어 모델 (ko) = mô hình ngôn ngữ lớn (vi); literature review = 문헌 리뷰 (ko) = tổng quan tài liệu (vi). "
          "If the text is already in a language, copy it unchanged for that language. Return only the JSON object.")


class Display(BaseModel):
    title: str = Field(min_length=1, max_length=400)
    research_question: str = Field(min_length=1, max_length=3000)
    scope: str = Field(default="", max_length=3000)


class DisplayOut(BaseModel):
    en: Display
    ko: Display
    vi: Display


def _check(o: DisplayOut) -> str | None:
    for lang in LANGS:
        err = language_error(getattr(o, lang), lang)
        if err:
            return f"{lang}: {err}"
    return None


def translate(title: str, question: str, scope: str = "") -> dict:
    user = f"Title: {title}\nResearch question: {question}\nScope: {scope or '(none: return an empty scope)'}"
    out = get_llm().structured(SYSTEM, user, DisplayOut, max_tokens=1200, check=_check)
    return out.model_dump()


def translate_project(project_id: str) -> bool:
    with session_scope() as db:
        p = db.get(ResearchProject, project_id)
        if p is None or p.display_i18n:
            return False
        title, question, scope = p.title, p.research_question, p.scope
    try:
        data = translate(title, question, scope)
    except Exception as e:  # noqa: BLE001  (display only; never break the workflow)
        log.warning("could not translate project %s: %s", project_id, e)
        return False
    with session_scope() as db:
        p = db.get(ResearchProject, project_id)
        if p is None or (p.title, p.research_question, p.scope) != (title, question, scope):
            return False                  # deleted or edited meanwhile
        p.display_i18n = data
    return True


def translate_in_background(project_ids: list[str] | None = None) -> None:
    """Translate the given projects, or every project that has no translation yet, in a daemon thread."""
    def run():
        ids = project_ids
        if ids is None:
            with session_scope() as db:
                ids = list(db.scalars(select(ResearchProject.id).where(ResearchProject.display_i18n.is_(None))))
        for pid in ids:
            translate_project(pid)
    threading.Thread(target=run, daemon=True, name="translate-titles").start()
