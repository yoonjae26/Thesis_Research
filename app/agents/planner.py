"""Step 1-2: intake and planning (spec §8)."""
from app.agents.lang_check import language_error
from app.agents import prompt_builders as pb
from app.agents import prompts
from app.agents.schemas import PlanOut
from app.core.config import get_settings
from app.core.exceptions import AppError
from app.database.models import ResearchProject
from app.integrations.llm import get_llm



def intake(p: ResearchProject) -> None:
    if len(p.research_question.strip()) < 10:
        raise AppError("The research question is too short. Describe it in more detail (at least 10 characters).")
    if p.language not in prompts.LANG:
        raise AppError("Report language must be vi, en or ko.")


def make_plan(p: ResearchProject) -> dict:
    intake(p)
    s = get_settings()
    system = pb.SYSTEMS["plan"](p.language, s.max_queries_per_run)
    user = pb.plan(p.title, p.research_question, p.scope)
    plan = get_llm().structured(system, user, PlanOut, max_tokens=1500,
                                 check=lambda o: language_error(o, p.language))
    plan.search_queries = [q.strip() for q in plan.search_queries if q.strip()][: s.max_queries_per_run]
    return plan.model_dump()
