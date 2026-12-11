# REST API

Base URL `http://127.0.0.1:8100`. Interactive docs: `/docs`. All errors: `{"error": code, "message": text}`
(422 adds `details`). Long steps return `202 {"run_id", "step", "status": "running"}`; poll `/status`.

| Method | Path | Body / query | Result |
|---|---|---|---|
| GET | `/api/health` | | LLM and embedding configuration |
| POST | `/api/research` | `title, research_question, scope, language (vi/en/ko), max_sources (3-15), providers` | project (201) |
| GET | `/api/research` | | projects, newest first |
| GET | `/api/research/{id}` | | project |
| PUT | `/api/research/{id}` | any project field | project |
| DELETE | `/api/research/{id}` | | 204; removes files, vectors, exports |
| POST | `/api/research/{id}/plan` | | 202, creates a new plan version |
| GET | `/api/research/{id}/plan` | | latest plan |
| PUT | `/api/research/{id}/plan` | `{"plan": {...}?, "approve": bool}` | new version / approval |
| POST | `/api/research/{id}/search` | | 202 (needs approved plan) |
| GET | `/api/research/{id}/sources` | | sources with metadata, verification, screening |
| PATCH | `/api/research/{id}/sources/{sid}` | `{"selected": bool}` | source |
| POST | `/api/research/{id}/documents` | multipart `file` (PDF), optional `source_id` | document (201) |
| GET | `/api/research/{id}/documents` | | documents with processing status |
| DELETE | `/api/research/{id}/documents/{did}` | | 204 |
| POST | `/api/research/{id}/process` | `?chain=true` | 202 |
| POST | `/api/research/{id}/analyze` | `?chain=true` | 202 |
| GET | `/api/research/{id}/analyses` | | summaries, comparison, synthesis, search log |
| POST | `/api/research/{id}/report` | | 202 |
| GET | `/api/research/{id}/report` | | latest report + `validation_json` |
| PUT | `/api/research/{id}/report` | `{"content_markdown"}` | new version, citations re-validated |
| GET | `/api/research/{id}/status` | | project status, latest run, last 60 events |
| GET | `/api/research/{id}/export` | `?format=md\|pdf` | file download |

`validation_json` fields: `used_keys`, `invalid_keys`, `unselected_keys`, `unverified_keys`,
`uncited_sentences` (paragraphs without a citation), `support` (claim, citations, verdict, reason),
`dropped_citations`, `doi` (verified / not_found / no_doi / errors).
