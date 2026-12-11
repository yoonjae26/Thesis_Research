"""API + end-to-end workflow with fake LLM/search/embedder (real FastAPI, SQLite, ChromaDB, PyMuPDF)."""
from app.agents import orchestrator
from app.core.exceptions import ProviderError
from app.integrations import scholarly
from tests.conftest import FakeSearch, make_pdf

NEW = {"title": "Agents in research", "research_question": "How do LLM agents support literature reviews?",
       "scope": "2023+", "language": "en", "max_sources": 4}


def run_sync(monkeypatch):
    """Run orchestrator steps in the request thread so the test can assert on results."""
    real = orchestrator.start
    monkeypatch.setattr(orchestrator, "start", lambda pid, step, chain=False, background=True:
                        real(pid, step, chain=chain, background=False))


def test_project_crud_and_validation(client):
    r = client.post("/api/research", json={**NEW, "research_question": "short"})
    assert r.status_code == 422 and r.json()["error"] == "validation_error" and "Traceback" not in r.text
    r = client.post("/api/research", json=NEW)
    assert r.status_code == 201
    pid = r.json()["id"]
    assert client.get("/api/research").json()[0]["id"] == pid
    assert client.put(f"/api/research/{pid}", json={"title": "Renamed"}).json()["title"] == "Renamed"
    assert client.get("/api/research/nope").status_code == 404
    assert client.delete(f"/api/research/{pid}").status_code == 204
    assert client.get(f"/api/research/{pid}").status_code == 404


def test_search_requires_approved_plan(client, monkeypatch):
    run_sync(monkeypatch)
    pid = client.post("/api/research", json=NEW).json()["id"]
    assert client.post(f"/api/research/{pid}/plan").status_code == 202
    r = client.post(f"/api/research/{pid}/search")
    assert r.status_code == 409 and "Confirm the plan" in r.json()["message"]


def test_full_workflow_end_to_end(client, env, monkeypatch, tmp_path):
    run_sync(monkeypatch)
    pid = client.post("/api/research", json=NEW).json()["id"]
    client.post(f"/api/research/{pid}/plan")
    plan = client.get(f"/api/research/{pid}/plan").json()
    assert len(plan["plan_json"]["search_queries"]) <= 4                     # capped by config
    edited = {**plan["plan_json"], "sub_questions": ["How do agents help literature review?"]}
    r = client.put(f"/api/research/{pid}/plan", json={"plan": edited, "approve": True})
    assert r.json()["approved_by_user"] and r.json()["version"] == 2

    assert client.post(f"/api/research/{pid}/search").status_code == 202
    srcs = client.get(f"/api/research/{pid}/sources").json()
    assert len([s for s in srcs if s["selected"]]) == 4                        # max_sources respected
    assert any(not s["selected"] and s["relevance"] == "low" for s in srcs)    # screened out, still visible
    assert len({s["doi"] for s in srcs}) == len(srcs)                         # deduplicated across providers
    assert all(s["doi"].startswith("10.1234/") for s in srcs)                 # only provider metadata

    pdf = make_pdf(tmp_path / "u.pdf", ["Large language model agents support literature review and citation checking. " * 4])
    r = client.post(f"/api/research/{pid}/documents", files={"file": ("u.pdf", pdf.read_bytes(), "application/pdf")})
    assert r.status_code == 201
    r = client.post(f"/api/research/{pid}/documents", files={"file": ("x.pdf", b"not a pdf", "application/pdf")})
    assert r.status_code == 422

    assert client.post(f"/api/research/{pid}/process", params={"chain": "true"}).status_code == 202
    st = client.get(f"/api/research/{pid}/status").json()
    assert st["run"]["step"] == "report" and st["run"]["status"] == "completed", st
    docs = client.get(f"/api/research/{pid}/documents").json()
    assert docs[0]["processing_status"] == "processed"

    an = client.get(f"/api/research/{pid}/analyses").json()
    assert len(an["source_summary"]) == 5                                     # 4 papers + uploaded PDF
    assert an["source_summary"][0]["evidence_chunks"] == []                   # invented chunk id removed
    comp = an["comparison"][0]
    assert all("S99" not in p["citations"] for p in comp["similarities"])     # fabricated citation removed
    assert comp["dropped_citations"][0]["invalid"] == ["S99"]

    rep = client.get(f"/api/research/{pid}/report").json()
    md, v = rep["content_markdown"], rep["validation_json"]
    assert v["invalid_keys"] == [] and v["used_keys"]
    for k in v["used_keys"]:
        assert f"**[{k}]**" in md                                            # every citation has a reference entry
    assert "S99" not in md
    assert all(x["verdict"] == "supported" for x in v["support"])

    r = client.put(f"/api/research/{pid}/report", json={"content_markdown": md + "\n\nNew claim about agents. [S42]\n"})
    assert r.json()["version"] == 2 and r.json()["validation_json"]["invalid_keys"] == ["S42"]
    exp = client.get(f"/api/research/{pid}/export", params={"format": "md"})
    assert exp.status_code == 200 and "[S42]" in exp.text
    pdf_exp = client.get(f"/api/research/{pid}/export", params={"format": "pdf"})
    assert pdf_exp.status_code in (200, 501)
    if pdf_exp.status_code == 200:
        assert pdf_exp.content.startswith(b"%PDF")

    assert client.delete(f"/api/research/{pid}").status_code == 204
    assert not (env["tmp"] / "up" / pid).exists()


def test_llm_failure_marks_step_failed_without_leaking(client, env, monkeypatch):
    run_sync(monkeypatch)
    env["llm"].fail_with = ProviderError("LLM call failed after 3 attempts: timeout.")
    pid = client.post("/api/research", json=NEW).json()["id"]
    client.post(f"/api/research/{pid}/plan")
    st = client.get(f"/api/research/{pid}/status").json()
    assert st["run"]["status"] == "failed" and "timeout" in st["run"]["error_message"]
    assert st["project_status"] == "failed"
    assert [c for c in env["llm"].calls if c != "DisplayOut"] == ["PlanOut"]   # retries live in the provider, no loop here


def test_search_api_errors_reported(client, env, monkeypatch):
    run_sync(monkeypatch)
    for n in ("openalex", "crossref", "arxiv"):
        scholarly.set_provider_override(n, FakeSearch(n, error=ProviderError(f"{n}: unreachable after 3 attempts (timeout).")))
    pid = client.post("/api/research", json=NEW).json()["id"]
    client.post(f"/api/research/{pid}/plan")
    client.put(f"/api/research/{pid}/plan", json={"approve": True})
    client.post(f"/api/research/{pid}/search")
    st = client.get(f"/api/research/{pid}/status").json()
    assert st["run"]["status"] == "failed" and "All search providers failed" in st["run"]["error_message"]


def test_empty_search_and_no_content_guard(client, env, monkeypatch):
    run_sync(monkeypatch)
    for n in ("openalex", "crossref", "arxiv"):
        scholarly.set_provider_override(n, FakeSearch(n, []))
    pid = client.post("/api/research", json=NEW).json()["id"]
    client.post(f"/api/research/{pid}/plan")
    client.put(f"/api/research/{pid}/plan", json={"approve": True})
    client.post(f"/api/research/{pid}/search")
    st = client.get(f"/api/research/{pid}/status").json()
    assert st["run"]["status"] == "completed"
    assert any("No relevant literature found" in e["message"] for e in st["events"])
    r = client.post(f"/api/research/{pid}/process")
    assert r.status_code == 409


def test_concurrent_step_is_rejected(client, env):
    pid = client.post("/api/research", json=NEW).json()["id"]
    from app.database.models import ResearchRun
    from app.database.session import session_scope
    with session_scope() as db:
        db.add(ResearchRun(project_id=pid, step="plan", status="running"))
    r = client.post(f"/api/research/{pid}/plan")
    assert r.status_code == 409
