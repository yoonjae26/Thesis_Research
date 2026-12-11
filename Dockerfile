# Thesis web app (FastAPI backend + web UI). The LLM runs elsewhere: point LLM_BASE_URL at any
# OpenAI-compatible endpoint (e.g. vLLM started with training/serve_vllm.sh).
#   docker run -p 8100:8100 -e LLM_BASE_URL=http://host:8000/v1 -e LLM_API_KEY=... -v thesis-data:/app/data ghcr.io/yoonjae26/thesis_research
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 HF_HOME=/app/data/hf
WORKDIR /app

COPY requirements.txt .
# CPU-only PyTorch keeps the image small; embeddings (multilingual-e5-small) run fine on CPU.
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch \
 && pip install -r requirements.txt

COPY alembic.ini .
COPY migrations ./migrations
COPY app ./app
COPY frontend/web ./frontend/web

RUN useradd --create-home --uid 1000 thesis && mkdir -p /app/data && chown -R thesis /app
USER thesis
VOLUME /app/data
EXPOSE 8100
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8100"]
