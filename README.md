# Semantic cache comparison

A local web interface that measures two ways to answer the same support question:

- **Direct:** generate an answer every time.
- **Cached:** search for a sufficiently similar earlier question, reuse its answer on a hit, or generate and store an answer on a miss.

It shows the response, elapsed time, generation-call count, and input/output usage for both paths. The two cold paths generate independently: the direct result never warms the cached path. Measurements include the actual local request work, rather than published benchmark numbers.

The default demonstration runs entirely offline. An optional adapter uses the real Redis LangCache REST API, and an optional generation adapter calls an already installed local Ollama model. Backend choices are explicit; a failed live service produces an error.

## Run

Python 3.11 or newer is the only dependency.

```powershell
python -m pip install -r requirements.txt
python app.py --port 8765
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765).

1. Compare the initial question to populate the cache.
2. Select **Is the monthly plan refundable?** and compare again.
3. The direct path generates again; the cached path should reuse the earlier answer.
4. Set a short lifetime and send a new question. Let that entry expire and ask it again to observe a miss. Lifetime applies when a new entry is stored; a hit does not change an older entry's expiration.

In demo mode, the "model" uses a fixed fictional policy, a deliberate 80 ms pause, and word-count usage estimates. The local cache uses a small, visible synonym/word matcher, **not embeddings**. These modes demonstrate control flow; their latency and usage are not a model benchmark.

## Real Redis LangCache

Create a LangCache cache yourself and define the custom attribute named `scope`. The adapter includes that attribute in every search and insert. Supply the base URL, cache ID, and API key only in your shell environment:

```powershell
$env:CACHE_MODE = "langcache"
$env:LANGCACHE_URL = "https://your-region.langcache.redis.io"
$env:LANGCACHE_ID = "your-cache-id"
$env:LANGCACHE_API_KEY = "<your-key>"
$env:CACHE_SCOPE = "my-example-account"
python app.py
```

The application sends `POST /v1/caches/{cacheId}/entries/search` before generation. On a miss it calls `POST /v1/caches/{cacheId}/entries`, passing the response, scope attribute, and per-entry `ttlMillis`. Search uses the requested `similarityThreshold` and exact/semantic strategies. Redis supplies embeddings and similarity; this application does not create or manage a Redis database.

A returned hit must also carry the expected scope and meet the threshold. The effective scope combines the server-selected account scope, model identity and `policy-v1`, so changing models cannot silently reuse demo answers. Change the policy version in `Comparison` when its underlying policy changes. Scope is assigned on the server, never from browser input. This loopback demonstration has no user authentication and is not an authenticated multi-tenant service.

## Real local generation with Ollama

Install a model in Ollama separately, then select it:

```powershell
$env:MODEL_MODE = "ollama"
$env:OLLAMA_URL = "http://127.0.0.1:11434"
$env:OLLAMA_MODEL = "your-installed-model"
python app.py
```

This calls `POST /api/chat` with streaming disabled. Input/output token counts come from Ollama's `prompt_eval_count` and `eval_count`. Missing usage stays "Not reported"; it is never replaced with an invented number. A cache hit makes no generation call and therefore uses zero generation tokens. Embedding/cache service usage and monetary costs are not reported by this interface.

`.env.example` documents the options; the program does not load that file automatically. The default server binds to `127.0.0.1`. No paid model API is called by this project.

## Code map

| Source file | Responsibility |
|---|---|
| `app.py` | Reads environment configuration, binds the local HTTP server, serves the interface and validates comparison requests. |
| `cache_compare/__init__.py` | Declares the comparison package. |
| `cache_compare/cache.py` | Shared cache-hit contract, explicit offline word similarity/TTL/scope cache, and actual LangCache HTTP search/store adapter. |
| `cache_compare/models.py` | Fictional support policy, deterministic demo generation and Ollama HTTP generation/usage parsing. |
| `cache_compare/service.py` | Runs the independent request paths, binds scope to model/policy, validates threshold/lifetime and measures elapsed time. |
| `static/index.html` | Accessible prompt, threshold/lifetime controls and side-by-side result regions. |
| `static/app.js` | Submits comparisons and renders results using text nodes, without interpreting answer HTML. |
| `static/style.css` | Responsive layout and keyboard-focus styling. |
| `tests/test_comparison.py` | Behavior tests and actual loopback HTTP fixtures for LangCache, Ollama and application routes. |
| `requirements.txt` | Documents the standard-library-only environment. |
| `.env.example` | Placeholder configuration reference; no real credentials. |
| `.gitignore` | Excludes secrets, bytecode, local environments and generated artifacts. |

```mermaid
flowchart LR
    UI[Browser prompt and settings] --> API[Local comparison server]
    API --> D[Direct generation]
    API --> C[Scoped cache search]
    C -->|hit| H[Reuse stored answer]
    C -->|miss| G[Generate independently]
    G --> S[Store answer with TTL]
    D --> R[Measured responses and usage]
    H --> R
    S --> R
    R --> UI
```

## Verification

```powershell
python -m unittest discover -s tests -v
```

The tests exercise cold/warm call counts, paraphrase matches, different-account isolation, expiration, model-specific scope, input validation, real HTTP routes and JSON contracts. Adapter tests use local fixture servers and inspect request paths, Bearer-header placement, attributes, similarity thresholds, TTL and response shapes.

The test suite does not contact managed LangCache or run a real Ollama model. Select those modes to measure your own services. Similarity can match questions that need different answers, so evaluate the threshold and expiry against your own labeled traffic before using cached responses in another application.

## Upstream references

- [Redis LangCache API and SDK examples](https://redis.io/docs/latest/develop/ai/context-engine/langcache/api-examples/)
- [Redis LangCache REST reference](https://redis.io/docs/latest/develop/ai/context-engine/langcache/api-reference/)
- [Redis's semantic caching application example](https://github.com/redis-developer/semantic-caching-with-redis-langcache)
- [Redis LangCache Python SDK and downloadable response-model source](https://pypi.org/project/langcache/)
- [Ollama chat API](https://docs.ollama.com/api/chat)

This is an independent application using the documented interfaces.

