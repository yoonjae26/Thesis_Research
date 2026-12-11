"""All settings come from environment variables or .env (spec §4.3, §13). Nothing secret is hard-coded."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_file_encoding="utf-8", extra="ignore")

    # storage
    database_url: str = f"sqlite:///{(ROOT / 'data' / 'research.db').as_posix()}"
    upload_dir: Path = ROOT / "data" / "uploads"
    vector_dir: Path = ROOT / "data" / "vector_db"
    export_dir: Path = ROOT / "data" / "exports"

    # LLM (any OpenAI-compatible endpoint, e.g. a self-hosted vLLM server)
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = "qwen3-32b-base"
    llm_timeout_s: float = 180.0
    llm_max_retries: int = 2
    llm_max_tokens: int = 2048
    llm_temperature: float = 0.2
    llm_disable_thinking: bool = True

    # scholarly search
    openalex_api_key: str = ""
    openalex_mailto: str = ""           # optional polite-pool contact; empty by default
    crossref_mailto: str = ""
    search_timeout_s: float = 20.0
    search_max_retries: int = 2
    max_queries_per_run: int = 4
    max_results_per_query: int = 10
    max_sources_per_project: int = 15

    # PDF + RAG
    max_upload_mb: int = 25
    max_files_per_project: int = 10
    chunk_size_chars: int = 1200
    chunk_overlap_chars: int = 200
    embedding_model: str = "intfloat/multilingual-e5-small"
    retrieval_top_k: int = 6
    max_context_chars: int = 9000

    # agent
    max_sources_to_analyze: int = 10
    max_support_checks: int = 30          # claims re-checked against evidence per report (each is one LLM call)
    step_timeout_s: float = 900.0


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    for d in (s.upload_dir, s.vector_dir, s.export_dir):
        d.mkdir(parents=True, exist_ok=True)
    return s
