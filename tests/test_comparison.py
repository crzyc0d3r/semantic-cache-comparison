"""Behavior and HTTP contract tests; no managed service or model is contacted."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app import make_server
from cache_compare.cache import LangCache, MemoryCache
from cache_compare.models import DemoModel, Generation, OllamaModel
from cache_compare.service import Comparison


class CountingModel:
    name = "Counted test model"
    usage_source = "Test counters"
    def __init__(self):
        self.calls = 0
    def generate(self, prompt):
        self.calls += 1
        return Generation("answer " + str(self.calls), 8, 3, self.usage_source)


class HTTPFixture:
    """Real local HTTP server to inspect the wire contract of both adapters."""
    def __init__(self):
        self.requests = []
        self.search_result = {"data": []}
        self.ollama_result = {"message": {"content": "A local answer"}, "prompt_eval_count": 9, "eval_count": 4}
        owner = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass
            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                owner.requests.append((self.path, dict(self.headers), payload))
                if self.path.endswith("/entries/search"):
                    result = owner.search_result
                elif self.path.endswith("/entries"):
                    result = {"entryId": "stored-id"}
                elif self.path == "/api/chat":
                    result = owner.ollama_result
                else:
                    self.send_error(404)
                    return
                data = json.dumps(result).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = "http://127.0.0.1:" + str(self.server.server_port)

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


class CacheTests(unittest.TestCase):
    def test_paraphrase_hit_scoping_and_expiry(self):
        now = [10.0]
        cache = MemoryCache(clock=lambda: now[0])
        cache.store("Can I get a refund for my monthly subscription?", "policy", 1000, "account-a")
        hit = cache.search("Is the monthly plan refundable?", 0.9, "account-a")
        self.assertEqual(hit.response, "policy")
        self.assertIsNone(cache.search("Is the monthly plan refundable?", 0.9, "account-b"))
        self.assertIsNone(cache.search("Is the annual plan refundable?", 0.9, "account-a"))
        now[0] = 11.0
        self.assertIsNone(cache.search("Is the monthly plan refundable?", 0.9, "account-a"))

    def test_cold_and_warm_paths_count_independent_calls(self):
        model = CountingModel()
        service = Comparison(MemoryCache(), model, "tenant-a")
        cold = service.compare("Can I get a refund for my monthly subscription?")
        self.assertEqual(model.calls, 2)
        self.assertEqual(cold["direct"]["answer"], "answer 1")
        self.assertEqual(cold["cached"]["answer"], "answer 2")
        warm = service.compare("Is the monthly plan refundable?")
        self.assertEqual(model.calls, 3)
        self.assertEqual(warm["cached"]["answer"], "answer 2")
        self.assertEqual(warm["cached"]["model_calls"], 0)
        self.assertEqual(warm["cached"]["input_tokens"], 0)
        self.assertGreaterEqual(warm["cached"]["latency_ms"], 0)

    def test_model_identity_is_part_of_trusted_scope(self):
        cache = MemoryCache()
        first = Comparison(cache, CountingModel(), "tenant-a")
        first.compare("refund")
        other_model = CountingModel()
        other_model.name = "Other model"
        second = Comparison(cache, other_model, "tenant-a")
        self.assertNotEqual(first.scope, second.scope)
        self.assertEqual(second.compare("refund")["cached"]["source"], "model")

    def test_validate_inputs(self):
        service = Comparison(MemoryCache(), CountingModel())
        for prompt, threshold, ttl in [("", .9, 1000), ("x"*1025, .9, 1000), ("x", float("nan"), 1000),
                                      ("x", True, 1000), ("x", 1.1, 1000), ("x", .9, True),
                                      ("x", .9, 0), ("x", .9, 1.5)]:
            with self.subTest(prompt=prompt[:20], threshold=threshold, ttl=ttl):
                with self.assertRaises(ValueError):
                    service.compare(prompt, threshold, ttl)

    def test_demo_is_explicit_about_usage(self):
        result = DemoModel().generate("Refund?")
        self.assertIn("not model tokens", result.usage_source)
        self.assertGreater(result.output_tokens, 0)


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.fixture = HTTPFixture()
        self.cache = LangCache(self.fixture.url, "cache-1", "fixture-value")
    def tearDown(self):
        self.fixture.close()

    def test_langcache_wire_contract(self):
        self.assertIsNone(self.cache.search("query", .91, "scope-a"))
        path, headers, payload = self.fixture.requests[-1]
        self.assertEqual(path, "/v1/caches/cache-1/entries/search")
        self.assertEqual(headers["Authorization"], "Bearer fixture-value")
        self.assertEqual(payload, {"prompt": "query", "similarityThreshold": .91,
                                  "attributes": {"scope": "scope-a"}, "searchStrategies": ["exact", "semantic"]})
        self.assertEqual(self.cache.store("query", "answer", 2500, "scope-a"), "stored-id")
        self.assertEqual(self.fixture.requests[-1][2]["ttlMillis"], 2500)
        self.assertEqual(self.fixture.requests[-1][2]["attributes"], {"scope": "scope-a"})

    def test_langcache_validates_returned_scope_threshold_and_shape(self):
        entry = {"id": "found", "prompt": "old question", "response": "old answer",
                 "similarity": .94, "attributes": {"scope": "scope-a"}, "searchStrategy": "semantic"}
        self.fixture.search_result = {"data": [entry]}
        self.assertEqual(self.cache.search("question", .9, "scope-a").entry_id, "found")
        self.assertIsNone(self.cache.search("question", .95, "scope-a"))
        self.assertIsNone(self.cache.search("question", .9, "scope-b"))
        self.fixture.search_result = {"results": []}
        with self.assertRaises(ValueError):
            self.cache.search("question", .9, "scope-a")
        self.fixture.search_result = {"data": [dict(entry, attributes=None)]}
        with self.assertRaises(ValueError):
            self.cache.search("question", .9, "scope-a")

    def test_ollama_payload_reported_and_missing_usage(self):
        model = OllamaModel(self.fixture.url, "fixture-model")
        result = model.generate("question")
        self.assertEqual((result.input_tokens, result.output_tokens), (9, 4))
        self.assertFalse(self.fixture.requests[-1][2]["stream"])
        self.fixture.ollama_result = {"message": {"content": "answer"}}
        self.assertIsNone(model.generate("question").input_tokens)
        self.fixture.ollama_result = {"message": {"content": "answer"}, "eval_count": "4"}
        with self.assertRaises(ValueError):
            model.generate("question")


class AppTests(unittest.TestCase):
    def setUp(self):
        self.model = CountingModel()
        self.server = make_server(port=0, comparison=Comparison(MemoryCache(), self.model, "http-account"))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = "http://127.0.0.1:" + str(self.server.server_port)
    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def post(self, payload, origin=None):
        headers = {"Content-Type": "application/json"}
        if origin:
            headers["Origin"] = origin
        with urlopen(Request(self.url + "/api/compare", data=json.dumps(payload).encode(), headers=headers)) as result:
            return json.load(result)

    def test_all_routes_and_real_http_comparison(self):
        for route, mime in [("/", "text/html"), ("/app.js", "text/javascript"), ("/style.css", "text/css"),
                            ("/api/settings", "application/json"), ("/favicon.ico", "image/x-icon")]:
            with self.subTest(route=route), urlopen(self.url + route) as result:
                self.assertEqual(result.status, 200)
                self.assertIn(mime, result.headers["Content-Type"])
                self.assertIn("default-src 'self'", result.headers["Content-Security-Policy"])
        cold = self.post({"prompt": "Can I get a refund for my monthly subscription?"})
        warm = self.post({"prompt": "Is the monthly plan refundable?"})
        self.assertEqual(cold["cached"]["source"], "model")
        self.assertEqual(warm["cached"]["source"], "cache")
        self.assertEqual(self.model.calls, 3)

    def test_caller_cannot_select_scope(self):
        with self.assertRaises(HTTPError) as error:
            self.post({"prompt": "x", "scope": "another-tenant"})
        self.assertEqual(error.exception.code, 400)
        self.assertEqual(self.model.calls, 0)

    def test_rejects_cross_origin(self):
        with self.assertRaises(HTTPError) as error:
            self.post({"prompt": "x"}, "https://unrelated.example")
        self.assertEqual(error.exception.code, 403)
        self.assertEqual(self.model.calls, 0)


if __name__ == "__main__":
    unittest.main()

