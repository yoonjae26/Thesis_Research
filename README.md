<p align="center"><img src="frontend/web/favicon.svg" width="72" alt="Thesis logo"></p>

<h1 align="center">thesis.</h1>
<p align="center"><b>Evidence-first research agent</b> — literature reviews where every claim points to a real, checked source.</p>

<p align="center"><img src="docs/screenshots/dashboard_en.png" width="860" alt="Thesis dashboard"></p>

Thesis is a web app that helps you do a literature review on a research question. It works in steps you can see:
plan → search real scholarly APIs (OpenAlex, Crossref, arXiv) → upload PDFs → RAG → analysis → report with
citations → citation check → export to Markdown or PDF. It never invents sources or DOIs: every reference comes
from provider metadata, and DOIs are checked against Crossref and doi.org.

The LLM is Qwen3-32B, served with vLLM and fine-tuned for this project with QLoRA on two GPUs.
Any OpenAI-compatible endpoint works; the fine-tuned adapter is optional.

## Interface

- English by default; Korean and Vietnamese are one click away (sidebar → *Interface language*). The choice is remembered.
- Session titles, research questions and scopes are translated once by the LLM and shown in the interface language;
  agent activity and error messages are translated too. Reports are written in the language chosen for each session
  (English, Korean or Vietnamese) and checked for it.
- Every `[S#]` in a report opens its source: metadata, DOI link, the agent's summary and each claim checked against it.

| Report with citation check | Sources (Vietnamese UI) | Dashboard (Korean UI) |
|---|---|---|
| <img src="docs/screenshots/report_en.png" width="300"> | <img src="docs/screenshots/sources_vi.png" width="300"> | <img src="docs/screenshots/dashboard_ko.png" width="300"> |

## Run

```bash
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt
cp .env.example .env              # set LLM_BASE_URL, LLM_API_KEY, LLM_MODEL
.venv/Scripts/alembic upgrade head

# LLM server (GPU machine): base model + LoRA adapter in one vLLM process on 127.0.0.1:8000
BASE_MODEL=/path/to/Qwen3-32B VLLM_API_KEY=... bash training/serve_vllm.sh

.venv/Scripts/python -m uvicorn app.main:app --port 8100     # open http://127.0.0.1:8100
```

### Docker

```bash
docker run -p 8100:8100 -v thesis-data:/app/data \
  -e LLM_BASE_URL=http://<llm-host>:8000/v1 -e LLM_API_KEY=... -e LLM_MODEL=research-agent-ft \
  ghcr.io/yoonjae26/thesis_research:latest
```

The image (CPU only) contains the web app; the LLM runs on a separate OpenAI-compatible server. A new image is
published to GitHub Packages with every release.

`LLM_MODEL=research-agent-ft` selects the fine-tuned model, and `qwen3-32b-base` selects the original.
Tests: `PYTHONPATH=. .venv/Scripts/python -m pytest -q` (30 tests; fakes for the LLM and search APIs are used only in tests).
To run a real end-to-end test: `PYTHONPATH=. .venv/Scripts/python scripts/smoke_e2e.py vi`.

Docs: [docs/architecture.md](docs/architecture.md), [docs/api.md](docs/api.md), [docs/user_guide.md](docs/user_guide.md).

## Fine-tuning

Reproduce (GPU machine, `training/requirements-train.txt`):

```bash
python -m training.build_sft collect && python -m training.build_sft tasks
python -m training.build_sft teach --urls http://127.0.0.1:8000/v1 && python -m training.build_sft export
BASE_MODEL=/path/to/Qwen3-32B torchrun --nproc_per_node 2 -m training.train_sft --config training/qlora_research.yaml
VLLM_API_KEY=... python -m training.evaluate --model base=URL@qwen3-32b-base --model ft=URL@research-agent-ft --judge URL@qwen3-32b-base
```

Training data, adapter weights and eval items are not in the repo (size, and paper abstracts belong to their publishers).


| Item | v1 | v2 (served) |
|---|---|---|
| Base model | Qwen3-32B | Qwen3-32B |
| Data | 783 train / 41 val | 851 train / 44 val |
| Tasks | plan, screen, summary, synthesis, citation check, compare | the same + **full report** |
| Data filter | schema, valid citation keys, every paragraph cited, labels on off-topic/distractor cases | the same + **language check** (answers in the wrong language are rejected and re-asked) |
| Method | QLoRA NF4, r=32, α=64, lr 1e-4, 2 epochs, DDP on 2 GPUs | same, 36 min |
| Eval loss / token accuracy | 0.272 / 0.902 | 0.255 / 0.904 |
| Manifest | [manifest_sft_v1.json](training/manifest_sft_v1.json) | [manifest_sft_v2.json](training/manifest_sft_v2.json) |

Data: real papers on 48 training topics. A teacher (Qwen3-32B in thinking mode) wrote the answers, and rule-based
checks filtered them. The prompts are the same ones the app uses (`app/agents/prompt_builders.py`).
Serving: vLLM FP8 + `--enable-lora`; the adapter is served as `research-agent-ft`.

Why v2: in v1, 103 of 122 Vietnamese summary examples were actually written in English, and there was no report task,
so real Vietnamese reports came out partly in English with empty sections. v2 fixes the data, and the app now adds
quality gates: a language check with feedback retries, non-empty report sections, and a citation editor that rewrites
paragraphs the evidence does not support.

### Evaluation of v2 vs base on 10 held-out topics (210 tasks in English, Korean and Vietnamese, temperature 0)

| Metric | Base | Fine-tuned v2 |
|---|---|---|
| Task pass rate, JSON enforced by the server (guided) | 85.2% | **91.4%** |
| Task pass rate, no enforcement (free) | 0.0% | **91.9%** |
| Valid JSON without enforcement | 0.0% | **100%** |
| Full report task pass rate (guided) | 65% | **100%** |
| Reports with every section filled | 100% | 100% |
| Paragraphs with citations | 88.7% | **100%** |
| Valid citation keys | 100% | 100% |
| Output in the requested language: English | 100% | 100% |
| Output in the requested language: Korean | 80.0% | **87.7%** |
| Output in the requested language: Vietnamese | **94.0%** | 91.0% |
| Claims supported (LLM judge) | 77.8% | **83.0%** |
| Off-topic papers screened as low relevance | 96.7% | **98.3%** |
| On-topic papers kept | **96%** | 91% |
| Negative claims rejected | 90% | 90% |
| Latency per call | 11.3 s | 12.8 s |

Language and pass-rate figures are for guided decoding. Without enforcement v2 keeps the requested language in 94.3% of
outputs (en 100%, ko 89.2%, vi 92.5%). In the app, the language check retries any output in the wrong language.
Full report: [training/eval_report_v2_20261211.json](training/eval_report_v2_20261211.json).

Real end-to-end run with v2 through the web UI (live APIs, English report, 13 sources found): 8 sources cited, 0 invalid
keys, 12/13 claims supported, a fake `[S42]` added in the editor was flagged, Markdown and PDF export worked, no
JavaScript errors. About 6 minutes from question to report.

### Evaluation of v1 on 10 held-out topics (180 tasks, temperature 0)

| Metric | Base | Fine-tuned |
|---|---|---|
| Task pass rate, JSON enforced by the server (guided) | 95.0% | **97.2%** |
| Task pass rate, no enforcement (free) | 0.6% | **96.7%** |
| Valid citation keys | 97.9% | **100%** |
| Paragraphs with citations | 99.3% | **100%** |
| Abstains on a distractor question | 100% | 100% |
| Off-topic papers screened as low relevance | 96.7% | 96.7% |
| On-topic papers kept | **95%** | 92% |
| Negative claims rejected | 90% | 90% |
| Claims supported (LLM judge) | **79.6%** | 75.0% |
| Latency per call | 7.8 s | 8.2 s |

Full report: [training/eval_report_20261211.json](training/eval_report_20261211.json).

Real end-to-end run with v1 (live APIs, Vietnamese, 8 sources), before and after fine-tuning:
- Base: 1 paragraph without citation, 8/11 claims supported.
- Fine-tuned: 0 paragraphs without citation, 0 invalid keys, 8/8 DOIs verified, 11/11 claims supported.

## Project layout

`app/` backend (FastAPI, agents, RAG, integrations) · `frontend/web/` web UI (plain HTML/CSS/JS, no build step, bundled Be Vietnam Pro font under SIL OFL 1.1) · `migrations/` Alembic · `tests/` pytest · `training/` data building, QLoRA, evaluation, serving · `docs/` architecture, API, user guide.

## Limitations and future work

- **Measured gains.** The fine-tuned model follows the output format without server-side JSON enforcement and always cites with valid keys. It does not show better evidence support on the held-out set: the judge scored 75% against 79.6% for the base. That difference is within noise for about 50 claims. Next step: train on more synthesis data with harder negative examples.
- **Screening.** Screening is the weakest task: pass rate 80% guided and 75% free.
- **OpenAlex quota.** The free per-IP daily budget runs out after about 100 calls. Set `OPENALEX_API_KEY` (free, registered with your own email) for heavier use. When OpenAlex is unavailable, Crossref and arXiv still work.
- **Paywalled papers.** Only abstracts are used unless you upload the PDF.
- **Model memory.** The 32B model in FP8 needs one large data-center GPU (well over 80 GB with the KV cache).

## Author

홍윤재 (Hong Yoonjae) — [github.com/yoonjae26](https://github.com/yoonjae26)

## License

MIT, see [LICENSE](LICENSE). The bundled font is under the SIL Open Font License ([frontend/web/fonts/OFL.txt](frontend/web/fonts/OFL.txt)).
