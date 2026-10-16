"""The independent direct path and search/generate/store path, measured locally."""
from __future__ import annotations

from dataclasses import asdict
import math
import threading
import time


class Comparison:
    def __init__(self, cache, model, scope="example-account"):
        if not scope:
            raise ValueError("CACHE_SCOPE must not be empty.")
        self.cache, self.model = cache, model
        self.scope = scope + "/" + model.name + "/policy-v1"
        self.lock = threading.Lock()

    def settings(self):
        return {"cache": self.cache.name, "model": self.model.name, "scope": self.scope,
                "usage_source": self.model.usage_source}

    def compare(self, prompt, threshold=0.9, ttl_ms=60000):
        if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 1024:
            raise ValueError("Enter a prompt between 1 and 1024 characters.")
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not math.isfinite(threshold) or not 0 <= threshold <= 1:
            raise ValueError("Similarity must be a number between 0 and 1.")
        if isinstance(ttl_ms, bool) or not isinstance(ttl_ms, int) or not 1 <= ttl_ms <= 31556952000:
            raise ValueError("TTL must be an integer between 1 and 31556952000 milliseconds.")
        prompt = prompt.strip()
        # Run sequentially so the direct call does not compete with the cached call for local inference.
        # The direct answer never seeds the cache; a cold cached path makes its own model call.
        with self.lock:
            start = time.perf_counter()
            direct = asdict(self.model.generate(prompt))
            direct.update(latency_ms=(time.perf_counter() - start) * 1000, source="model", model_calls=1)
            start = time.perf_counter()
            hit = self.cache.search(prompt, threshold, self.scope)
            if hit:
                cached = {"answer": hit.response, "input_tokens": 0, "output_tokens": 0,
                          "usage_source": self.model.usage_source, "source": "cache", "model_calls": 0,
                          "matched_prompt": hit.prompt, "similarity": hit.similarity, "entry_id": hit.entry_id}
            else:
                cached = asdict(self.model.generate(prompt))
                entry_id = self.cache.store(prompt, cached["answer"], ttl_ms, self.scope)
                cached.update(source="model", model_calls=1, matched_prompt=None, similarity=None, entry_id=entry_id)
            cached["latency_ms"] = (time.perf_counter() - start) * 1000
        return {"prompt": prompt, "direct": direct, "cached": cached, "settings": self.settings(),
                "threshold": threshold, "ttl_ms": ttl_ms}

