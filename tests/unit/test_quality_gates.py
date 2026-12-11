"""Output-language gate, bounded content retries, inline citation normalisation, claim revision, run recovery."""
import json

import pytest

from app.agents.lang_check import detect, language_error
from app.agents.report_agent import inline_keys, paras
from app.agents.schemas import SummaryOut
from app.core.exceptions import LLMOutputError
from app.integrations.llm.base import LLMProvider

EN = "The study investigates how a language model agent supports research question co-creation with human researchers."
VI = "Nghiên cứu khám phá cách hệ thống AI dựa trên mô hình ngôn ngữ hỗ trợ phát triển câu hỏi nghiên cứu cùng con người."
KO = "이 연구는 언어 모델 기반 에이전트가 연구자와 함께 연구 질문을 만드는 과정을 어떻게 지원하는지 조사합니다."


def test_detect_languages_and_short_text():
    assert (detect(EN), detect(VI), detect(KO)) == ("en", "vi", "ko")
    assert detect("RAG [S1]") is None                                  # too short to judge
    assert language_error({"summary": EN, "citations": ["S1"]}, "vi").startswith("the text fields are written in English")
    assert language_error({"summary": VI, "search_queries": [EN]}, "vi") is None   # queries are English by design


class Scripted(LLMProvider):
    def __init__(self, answers):
        self.answers, self.prompts = list(answers), []

    def chat(self, system, user, *, json_schema=None, max_tokens=None, temperature=None):
        self.prompts.append(user)
        return self.answers.pop(0)


def _summ(text):
    return json.dumps({"summary": text})


def test_structured_retries_on_wrong_language_with_feedback():
    llm = Scripted([_summ(EN), _summ(VI)])
    out = llm.structured("s", "u", SummaryOut, check=lambda o: language_error(o, "vi"))
    assert out.summary == VI and len(llm.prompts) == 2
    assert "must be written in Vietnamese" in llm.prompts[1]


def test_structured_keeps_last_valid_answer_when_content_rule_never_passes():
    llm = Scripted([_summ(EN)] * 3)
    out = llm.structured("s", "u", SummaryOut, check=lambda o: language_error(o, "vi"), check_attempts=2)
    assert out.summary == EN and len(llm.prompts) == 3                 # bounded: 1 + 2 retries


def test_structured_still_fails_on_invalid_json():
    with pytest.raises(LLMOutputError):
        Scripted(["nope", "still nope"]).structured("s", "u", SummaryOut)


def test_inline_citations_become_clickable_without_duplicates():
    assert inline_keys("Agents help (S1, S3).") == "Agents help [S1, S3]."
    md = paras([{"text": "Agents help (S1, S3).", "citations": ["S1", "S3", "S4"]},
                {"text": "Weak claim.", "citations": ["S2"], "unsupported": "not confirmed"}])
    assert md.split("\n\n")[0] == "Agents help [S1, S3]. [S4]"
    assert md.split("\n\n")[1] == "Weak claim. [S2] _(not confirmed)_"


def test_unsupported_claim_is_revised_then_rechecked(client, env, monkeypatch):
    """A claim judged not_supported is rewritten from its evidence once and checked again."""
    from tests.integration.test_workflow_api import NEW, run_sync
    fake = env["llm"]
    verdicts = iter(["not_supported"] + ["supported"] * 100)
    real_chat = fake.chat

    def chat(system, user, *, json_schema=None, **kw):
        title = (json_schema or {}).get("title", "")
        if title == "CheckOut":
            fake.calls.append(title)
            return json.dumps({"verdict": next(verdicts), "reason": "r"})
        if title == "CitedPoint":
            fake.calls.append(title)
            return json.dumps({"text": "Agents support literature search, according to the evidence.", "citations": ["S1"]})
        return real_chat(system, user, json_schema=json_schema, **kw)

    monkeypatch.setattr(fake, "chat", chat)
    run_sync(monkeypatch)
    pid = client.post("/api/research", json=NEW).json()["id"]
    client.post(f"/api/research/{pid}/plan")
    client.put(f"/api/research/{pid}/plan", json={"approve": True})
    client.post(f"/api/research/{pid}/search")
    client.post(f"/api/research/{pid}/process", params={"chain": "true"})
    rep = client.get(f"/api/research/{pid}/report").json()
    revised = [x for x in rep["validation_json"]["support"] if x.get("revised")]
    assert len(revised) == 1 and revised[0]["verdict"] == "supported"
    assert "according to the evidence" in rep["content_markdown"]
    assert revised[0]["original"] not in rep["content_markdown"].split("## ")[1]   # replaced in its section


def test_interrupted_runs_are_marked_failed_on_startup(env):
    from app.agents.orchestrator import recover_interrupted
    from app.database.models import ResearchProject, ResearchRun
    from app.database.session import session_scope
    with session_scope() as db:
        p = ResearchProject(title="T", research_question="A long enough question?", language="en")
        db.add(p)
        db.flush()
        db.add(ResearchRun(project_id=p.id, step="analyze", status="running"))
    assert recover_interrupted() == 1
    with session_scope() as db:
        run = db.query(ResearchRun).one()
        assert run.status == "failed" and "server restarted" in run.error_message
    assert recover_interrupted() == 0


def test_project_titles_are_translated_for_display(client, env):
    from app.agents import translator
    r = client.post("/api/research", json={"title": "Ứng dụng AI Agent", "research_question": "AI Agent hỗ trợ nghiên cứu khoa học như thế nào?"})
    pid = r.json()["id"]
    assert translator.translate_project(pid) in (True, False)   # the background thread may have done it already
    p = client.get(f"/api/research/{pid}").json()
    assert p["display_i18n"]["ko"]["title"] == "ko title"
    client.put(f"/api/research/{pid}", json={"title": "A new title"})
    with __import__("app.database.session", fromlist=["x"]).session_scope() as db:
        from app.database.models import ResearchProject
        db.get(ResearchProject, pid).display_i18n = None
    assert translator.translate_project(pid) is True
    assert client.get(f"/api/research/{pid}").json()["display_i18n"]["en"]["title"] == "en title"
