"""Runs the full workflow in-process against the real LLM and real scholarly APIs (no mocks)."""
import json
import sys
import time

from app.agents import orchestrator
from app.api.schemas import ProjectCreate
from app.database.repositories import projects as repo
from app.database.repositories import sources as source_repo
from app.database.session import session_scope
from app.services import research_service

lang = sys.argv[1] if len(sys.argv) > 1 else "vi"
with session_scope() as db:
    p = research_service.create(db, ProjectCreate(
        title="Ứng dụng AI Agent trong nghiên cứu khoa học" if lang == "vi" else "AI agents for scientific research",
        research_question="Các hệ thống AI Agent dựa trên LLM hỗ trợ quy trình nghiên cứu khoa học (tìm tài liệu, tổng quan, thí nghiệm) như thế nào, và hạn chế của chúng là gì?",
        scope="Bài báo từ 2023 trở đi", language=lang, max_sources=8))
    pid = p.id
print("project", pid)


def run(step, **kw):
    t = time.time()
    orchestrator.start(pid, step, background=False, **kw)
    with session_scope() as db:
        r = repo.latest_run(db, pid)
        print(f"[{step}] {r.status} in {time.time() - t:.0f}s {r.error_message or ''}")
        for e in repo.events(db, pid, 200):
            if e.step == step:
                print("   ", e.level, e.message)
        assert r.status == "completed", r.error_message


run("plan")
with session_scope() as db:
    print(json.dumps(repo.latest_plan(db, pid).plan_json, ensure_ascii=False, indent=1))
    research_service.update_plan(db, pid, None, approve=True)
run("search")
with session_scope() as db:
    for s in source_repo.list_for(db, pid):
        print(s.cite_key, s.provider, s.publication_year, s.doi, "| abs" if s.abstract else "| NO ABS", "|", s.title[:80])
run("process")
run("analyze")
run("report")
with session_scope() as db:
    r = repo.latest_report(db, pid)
    open(f"data/exports/smoke_{lang}.md", "w", encoding="utf-8").write(r.content_markdown)
    v = r.validation_json
    print(json.dumps({k: v[k] for k in ("used_keys", "invalid_keys", "unverified_keys")}, ensure_ascii=False))
    print("uncited", len(v["uncited_sentences"]), "dropped", len(v["dropped_citations"]))
    print("support", [x["verdict"] for x in v["support"]])
print("PROJECT", pid)
