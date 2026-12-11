"""OpenAI-compatible chat endpoint (e.g. a self-hosted vLLM server)."""
import logging
import time

import httpx

from app.core.config import Settings
from app.core.exceptions import ConfigError, ProviderError
from app.integrations.llm.base import LLMProvider

log = logging.getLogger(__name__)


class OpenAICompatProvider(LLMProvider):
    name = "openai_compat"

    def __init__(self, s: Settings, client: httpx.Client | None = None):
        if not s.llm_base_url:
            raise ConfigError("LLM is not configured. Set LLM_BASE_URL (and LLM_API_KEY) in the .env file.")
        self.s = s
        self.model = s.llm_model
        self.client = client or httpx.Client(timeout=s.llm_timeout_s)

    def chat(self, system, user, *, json_schema=None, max_tokens=None, temperature=None) -> str:
        body = {
            "model": self.s.llm_model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_tokens": max_tokens or self.s.llm_max_tokens,
            "temperature": self.s.llm_temperature if temperature is None else temperature,
        }
        if self.s.llm_disable_thinking:
            body["chat_template_kwargs"] = {"enable_thinking": False}
        if json_schema is not None:
            body["response_format"] = {"type": "json_schema",
                                       "json_schema": {"name": "output", "schema": json_schema}}
        headers = {"Authorization": f"Bearer {self.s.llm_api_key}"} if self.s.llm_api_key else {}
        url = self.s.llm_base_url.rstrip("/") + "/chat/completions"
        err = ""
        for attempt in range(self.s.llm_max_retries + 1):
            try:
                r = self.client.post(url, json=body, headers=headers)
                if r.status_code in (429, 500, 502, 503, 504):
                    err = f"HTTP {r.status_code}"
                elif r.status_code >= 400:
                    raise ProviderError(f"LLM rejected the request (HTTP {r.status_code}).")
                else:
                    return r.json()["choices"][0]["message"]["content"] or ""
            except httpx.TimeoutException:
                err = "timeout"
            except httpx.TransportError as e:
                err = f"connection failed ({type(e).__name__})"
            log.warning("LLM call failed (%s), attempt %d", err, attempt + 1)
            if attempt < self.s.llm_max_retries:
                time.sleep(min(2 ** attempt, 8))
        raise ProviderError(f"LLM call failed after {self.s.llm_max_retries + 1} attempts: {err}.")
