"""Explicit local demo and optional Ollama generation backends."""
from __future__ import annotations

from dataclasses import dataclass
import json
import time
from urllib.request import Request, urlopen

SYSTEM = (
    "You are a support assistant for a fictional subscription service. "
    "Example policy: monthly plans can be refunded within seven days of purchase. "
    "Annual plans require support review. Answer only from this policy; say when it does not answer."
)


@dataclass(frozen=True)
class Generation:
    answer: str
    input_tokens: int | None
    output_tokens: int | None
    usage_source: str


class DemoModel:
    name = "Local deterministic demo"
    usage_source = "Demo word counts; not model tokens"

    def generate(self, prompt: str) -> Generation:
        time.sleep(0.08)
        if any(word in prompt.lower() for word in ("refund", "money back")):
            answer = "Example policy: monthly plans can be refunded within seven days of purchase. Annual plans require support review."
        else:
            answer = "The example policy only covers refunds: monthly plans within seven days; annual plans require support review."
        return Generation(answer, len((SYSTEM + " " + prompt).split()), len(answer.split()), self.usage_source)


class OllamaModel:
    usage_source = "Ollama reported token counts"

    def __init__(self, base_url: str, model: str):
        if not base_url or not model:
            raise ValueError("Ollama requires OLLAMA_URL and OLLAMA_MODEL.")
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.name = "Ollama: " + model

    def generate(self, prompt: str) -> Generation:
        request = Request(
            self.base_url + "/api/chat",
            data=json.dumps({"model": self.model, "stream": False,
                             "messages": [{"role": "system", "content": SYSTEM},
                                          {"role": "user", "content": prompt}]}).encode(),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        with urlopen(request, timeout=120) as response:
            result = json.load(response)
        if not isinstance(result, dict) or not isinstance(result.get("message"), dict):
            raise ValueError("Ollama returned an invalid message.")
        answer = result["message"].get("content")
        if not isinstance(answer, str) or not answer.strip():
            raise ValueError("Ollama returned no answer text.")
        def count(key):
            value = result.get(key)
            if value is None:
                return None
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError("Ollama returned invalid token usage.")
            return value
        return Generation(answer, count("prompt_eval_count"), count("eval_count"), self.usage_source)

