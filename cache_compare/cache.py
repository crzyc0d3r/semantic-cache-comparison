"""In-memory teaching cache and the documented Redis LangCache REST adapter."""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import re
import threading
import time
from urllib.parse import quote
from urllib.request import Request, urlopen
from uuid import uuid4


@dataclass(frozen=True)
class Hit:
    entry_id: str
    prompt: str
    response: str
    similarity: float


def features(text: str) -> set[str]:
    """Small, explicit word matcher for the offline example; not embeddings."""
    synonyms = {"refundable": "refund", "subscription": "plan", "subscriptions": "plan"}
    stop = set("a an the is are can i get for my me do does how what after buying it of to".split())
    return {synonyms.get(w, w) for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in stop}


def similarity(left: str, right: str) -> float:
    a, b = features(left), features(right)
    return len(a & b) / math.sqrt(len(a) * len(b)) if a and b else float(left == right)


class MemoryCache:
    name = "Local demonstration cache"

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.entries: list[dict] = []
        self.lock = threading.Lock()

    def search(self, prompt: str, threshold: float, scope: str) -> Hit | None:
        with self.lock:
            self.entries = [entry for entry in self.entries if entry["expires"] > self.clock()]
            candidates = [
                Hit(e["id"], e["prompt"], e["response"], similarity(prompt, e["prompt"]))
                for e in self.entries if e["scope"] == scope
            ]
            candidates = [hit for hit in candidates if hit.similarity >= threshold]
            return max(candidates, key=lambda hit: hit.similarity, default=None)

    def store(self, prompt: str, response: str, ttl_ms: int, scope: str) -> str:
        entry_id = str(uuid4())
        with self.lock:
            self.entries.append({"id": entry_id, "prompt": prompt, "response": response,
                                 "scope": scope, "expires": self.clock() + ttl_ms / 1000})
        return entry_id


class LangCache:
    name = "Redis LangCache"

    def __init__(self, base_url: str, cache_id: str, api_key: str):
        if not base_url or not cache_id or not api_key:
            raise ValueError("LangCache requires LANGCACHE_URL, LANGCACHE_ID and LANGCACHE_API_KEY.")
        self.base_url = base_url.rstrip("/") + "/v1/caches/" + quote(cache_id, safe="")
        self.api_key = api_key

    def _post(self, suffix: str, payload: dict) -> dict:
        request = Request(
            self.base_url + suffix, data=json.dumps(payload).encode(), method="POST",
            headers={"Authorization": "Bearer " + self.api_key, "Content-Type": "application/json"},
        )
        with urlopen(request, timeout=30) as response:
            result = json.load(response)
        if not isinstance(result, dict):
            raise ValueError("LangCache returned a malformed JSON object.")
        return result

    def search(self, prompt: str, threshold: float, scope: str) -> Hit | None:
        result = self._post("/entries/search", {
            "prompt": prompt, "similarityThreshold": threshold,
            "attributes": {"scope": scope}, "searchStrategies": ["exact", "semantic"],
        })
        entries = result.get("data")
        if not isinstance(entries, list):
            raise ValueError("LangCache search response is missing its data array.")
        hits = []
        for entry in entries:
            if not isinstance(entry, dict) or not isinstance(entry.get("attributes"), dict):
                raise ValueError("LangCache returned invalid entry attributes.")
            if entry["attributes"].get("scope") != scope:
                continue
            score = entry.get("similarity")
            if isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 1:
                raise ValueError("LangCache returned an invalid similarity.")
            if score >= threshold:
                if not all(isinstance(entry.get(key), str) for key in ("id", "prompt", "response")):
                    raise ValueError("LangCache returned an invalid entry.")
                hits.append(Hit(entry["id"], entry["prompt"], entry["response"], score))
        return max(hits, key=lambda hit: hit.similarity, default=None)

    def store(self, prompt: str, response: str, ttl_ms: int, scope: str) -> str:
        result = self._post("/entries", {
            "prompt": prompt, "response": response, "attributes": {"scope": scope}, "ttlMillis": ttl_ms,
        })
        if not isinstance(result.get("entryId"), str):
            raise ValueError("LangCache store response is missing entryId.")
        return result["entryId"]

