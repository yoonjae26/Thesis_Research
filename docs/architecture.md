# Architecture

```
Web UI (frontend/web, served at /)  ──HTTP──►  FastAPI (app/main.py, app/api/routes under /api)
                                         │
                                         ▼
                              Research Orchestrator (app/agents/orchestrator.py)
                              fixed state machine, one worker thread per step
     ┌───────────┬──────────────┬───────────────┬───────────────┬──────────────┬───────────────┐
  Planner    Search agent    Document service   Analysis agent   Citation agent   Report agent
 (plan JSON) OpenAlex+Crossref+arXiv  PDF→chunks→      summaries,       DOI check,       narrative (LLM) +
             dedupe, screening  embeddings       comparison,      key validation,  deterministic method,
                                                 synthesis (RAG)  support check    table, references
     └───────────┴──────────────┴───────────────┴───────────────┴──────────────┴───────────────┘
                                         │
        SQLite (SQLAlchemy + Alembic)  ·  ChromaDB (one collection per project)  ·  data/uploads
                                         │
                 LLM provider interface ──► vLLM (OpenAI-compatible), self-hosted
                                            Qwen3-32B FP8 + research-agent LoRA adapter
```

## Layers

| Layer | Folder | Notes |
|---|---|---|
| UI | `frontend/web/` | Static single-page app (HTML/CSS/vanilla JS, no build step, no external requests) served by FastAPI at `/`; talks only to the REST API. Its Markdown renderer escapes all text, so document content cannot inject HTML. |
| API | `app/api/` | Pydantic request/response schemas; errors are `{error, message}` without stack traces. |
| Business logic | `app/services/` | Project CRUD, uploads/ingestion, report versions and export. |
| AI logic | `app/agents/` | One module per agent, prompts in `prompts.py`, user-message builders in `prompt_builders.py` (shared with training). |
| Integrations | `app/integrations/` | `llm/` (provider interface + OpenAI-compatible client), `scholarly/` (OpenAlex, Crossref, doi.org). |
| RAG | `app/rag/` | PyMuPDF loader, cleaner, page-aware chunker, E5 embeddings, Chroma store, retriever. |
| Data | `app/database/` | Models (spec §6 + `agent_events`), session, repositories; migrations in `migrations/`. |

## Workflow and states

| Step | Endpoint | Output stored | Guard |
|---|---|---|---|
| plan | `POST /plan` | `research_plans` (versioned) | — |
| approve/edit | `PUT /plan` | new plan version, `approved_by_user` | — |
| search | `POST /search` | `sources` (+ screening), `analyses.search_log` | plan approved |
| process | `POST /process` | `document_chunks`, Chroma vectors | ≥1 selected source |
| analyze | `POST /analyze` | `analyses` (source_summary, comparison, synthesis) | chunks exist |
| report | `POST /report` | `reports` (versioned, with `validation_json`) | analyses exist |

A step is refused (HTTP 409) while another step of the same project is running. `?chain=true` on
`process`/`analyze` continues to the following steps. Every step writes a `research_runs` row and
`agent_events` messages, which the UI polls (no chain-of-thought is shown, only task-level status).

## Reliability rules implemented

- **No invented sources**: sources come only from OpenAlex/Crossref responses or user PDFs; DOIs are checked
  against Crossref and, for non-Crossref DOIs (e.g. arXiv/DataCite), against the doi.org handle API.
- **Citations**: the LLM cites keys `S1..Sn`; keys not among the sources given to that call are removed and
  logged (`dropped_citations`); the final report is re-validated (invalid keys, unselected sources, paragraphs
  without a citation) and up to `MAX_SUPPORT_CHECKS` (30) claims are re-checked against retrieved evidence by the
  Citation Checker. A claim judged *not supported* is rewritten once from that evidence by the Citation Editor and
  checked again; if it is still unsupported it stays in the report with a visible ⚠ flag, and if the evidence
  supports nothing in it, it is removed. The original text and both verdicts are kept in `validation_json.support`.
- **Output language**: sources are mostly English, so models drift into English. Every prose output is checked
  by `app/agents/lang_check.py` (script statistics, no model); on a mismatch the model is told why and retried
  (bounded); the report narrative schema requires non-empty executive summary, background, discussion and conclusion.
- **Interrupted runs**: at startup, runs left "running" by a previous server process are marked failed with a
  clear message, so the UI offers to run the step again instead of waiting forever.
- **Evidence-only prompts**: document text is wrapped in `<evidence>`/`<source>` tags and declared to be data;
  rule 7 tells the model to ignore instructions inside it (prompt-injection defence).
- **Bounded work**: max queries, results, sources, files, upload size, context characters, LLM tokens,
  retries (exponential back-off) and a per-step timeout, all from configuration.
- **JSON outputs**: every LLM task has a Pydantic schema, uses vLLM guided JSON, and is validated with a bounded retry.

## Swapping components

- LLM: any OpenAI-compatible server via `LLM_BASE_URL`/`LLM_MODEL`; or add a class implementing `LLMProvider.chat`.
- Search: add a `SearchProvider` subclass and register it in `app/integrations/scholarly/__init__.py`.
- Vector store: implement `VectorStore` (e.g. Qdrant) and return it from `get_store()`.
