"""FastAPI entry point:  uvicorn app.main:app --port 8100   (API under /api, web UI at /)"""
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import documents, reports, research
from app.core.config import get_settings
from app.core.exceptions import AppError
from app.core.logging import setup_logging

setup_logging()
log = logging.getLogger("app")
WEB = Path(__file__).resolve().parents[1] / "frontend" / "web"


@asynccontextmanager
async def lifespan(_: FastAPI):
    from app.agents.orchestrator import recover_interrupted
    try:
        n = recover_interrupted()
        if n:
            log.warning("marked %d interrupted run(s) as failed", n)
    except Exception:  # noqa: BLE001  (a missing/new database must not stop the server)
        log.exception("could not check for interrupted runs")
    if get_settings().llm_base_url:
        from app.agents.translator import translate_in_background
        translate_in_background()          # sessions created before display translations existed
    yield


app = FastAPI(title="Thesis — evidence-first research agent", version="1.2.0", lifespan=lifespan)
app.include_router(research.router)
app.include_router(documents.router)
app.include_router(reports.router)


@app.exception_handler(AppError)
async def app_error(_: Request, e: AppError):
    return JSONResponse(status_code=e.status_code, content={"error": e.code, "message": e.message})


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, e: RequestValidationError):
    details = [{"field": ".".join(str(x) for x in err["loc"][1:]), "message": err["msg"]} for err in e.errors()]
    return JSONResponse(status_code=422, content={"error": "validation_error", "message": "Invalid input.",
                                                  "details": details})


@app.exception_handler(Exception)
async def unexpected(_: Request, e: Exception):
    log.exception("unhandled error")       # full trace in the server log only, never to the client
    return JSONResponse(status_code=500, content={"error": "internal_error", "message": "Internal server error."})


@app.get("/api/health")
def health():
    s = get_settings()
    return {"status": "ok", "llm_configured": bool(s.llm_base_url), "llm_model": s.llm_model,
            "embedding_model": s.embedding_model}


# Web UI: static files, no build step. Mounted last so every /api route above takes precedence.
if WEB.is_dir():
    app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
