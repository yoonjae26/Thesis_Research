"""LLM provider abstraction (spec §4.1): the agents only see `LLMProvider`, so the model or server can
change without touching agent code."""
import json
import re
from abc import ABC, abstractmethod
from typing import Callable, TypeVar

from pydantic import BaseModel, ValidationError

from app.core.exceptions import LLMOutputError

T = TypeVar("T", bound=BaseModel)


class LLMProvider(ABC):
    name = "base"
    model = ""

    @abstractmethod
    def chat(self, system: str, user: str, *, json_schema: dict | None = None, max_tokens: int | None = None,
             temperature: float | None = None) -> str:
        """Return the assistant text. Raise ProviderError after limited retries."""

    def structured(self, system: str, user: str, schema: type[T], *, max_tokens: int | None = None,
                   attempts: int = 2, check: Callable[[T], str | None] | None = None,
                   check_attempts: int = 2) -> T:
        """Ask for JSON matching `schema`; validate, and retry a bounded number of times (spec §9).

        `check` is an extra content rule (e.g. output language). When it fails, the model gets the reason and
        another try, at most `check_attempts` extra calls; after that the last valid answer is returned, so a
        content rule never turns a usable answer into a failed step."""
        js = schema.model_json_schema()
        last, best = "", None
        tries = attempts + (check_attempts if check else 0)
        bad_json = bad_content = 0
        for i in range(tries):
            if i == 0:
                prompt = user
            elif best is not None:
                prompt = f"{user}\n\nYour previous answer was rejected: {last}. Return the corrected JSON object."
            else:
                prompt = (f"{user}\n\nYour previous answer was not valid JSON for the schema ({last}). "
                          "Return ONLY one JSON object that matches the schema.")
            raw = self.chat(system, prompt, json_schema=js, max_tokens=max_tokens)
            try:
                obj = schema.model_validate(extract_json(raw))
            except (ValueError, ValidationError) as e:
                last = str(e).splitlines()[0][:200]
                bad_json += 1
                if bad_json >= attempts:
                    break
                continue
            problem = check(obj) if check else None
            if not problem:
                return obj
            best, last = obj, problem
            bad_content += 1
            if bad_content > check_attempts:
                break
        if best is not None:
            return best
        raise LLMOutputError(f"The model did not return valid JSON after {attempts} attempts ({last}).")


_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def extract_json(text: str) -> dict:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    m = _FENCE.search(text)
    if m:
        text = m.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        a, b = text.find("{"), text.rfind("}")
        if a >= 0 and b > a:
            return json.loads(text[a:b + 1])
        raise ValueError("no JSON object in the answer")
