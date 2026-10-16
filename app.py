"""Start the local comparison interface. Configuration is read from environment."""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError

from cache_compare.cache import LangCache, MemoryCache
from cache_compare.models import DemoModel, OllamaModel
from cache_compare.service import Comparison

STATIC = Path(__file__).parent / "static"


def configured_comparison():
    cache_mode = os.getenv("CACHE_MODE", "memory")
    model_mode = os.getenv("MODEL_MODE", "demo")
    if cache_mode == "memory":
        cache = MemoryCache()
    elif cache_mode == "langcache":
        cache = LangCache(os.getenv("LANGCACHE_URL", ""), os.getenv("LANGCACHE_ID", ""),
                          os.getenv("LANGCACHE_API_KEY", ""))
    else:
        raise ValueError("CACHE_MODE must be memory or langcache.")
    if model_mode == "demo":
        model = DemoModel()
    elif model_mode == "ollama":
        model = OllamaModel(os.getenv("OLLAMA_URL", "http://127.0.0.1:11434"), os.getenv("OLLAMA_MODEL", ""))
    else:
        raise ValueError("MODEL_MODE must be demo or ollama.")
    # Bind namespace to a trusted server setting, never to caller-controlled JSON.
    return Comparison(cache, model, os.getenv("CACHE_SCOPE", "example-account"))


def make_server(host="127.0.0.1", port=8765, comparison=None):
    service = comparison or configured_comparison()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass  # Prompts and credentials are not written to access logs.

        def respond(self, status, body, content_type="application/json; charset=utf-8"):
            data = json.dumps(body, allow_nan=False).encode() if isinstance(body, (dict, list)) else body
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/api/settings":
                return self.respond(200, service.settings())
            assets = {"/": ("index.html", "text/html; charset=utf-8"),
                      "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                      "/style.css": ("style.css", "text/css; charset=utf-8"),
                      "/favicon.ico": (None, "image/x-icon")}
            if self.path not in assets:
                return self.respond(404, {"error": "Route not found."})
            filename, mime = assets[self.path]
            self.respond(200, (STATIC / filename).read_bytes() if filename else b"", mime)

        def do_POST(self):
            if self.path != "/api/compare":
                return self.respond(404, {"error": "Route not found."})
            # Same-origin local interface; reject form posts from other websites.
            origin = self.headers.get("Origin")
            if origin and origin != "http://" + self.headers.get("Host", ""):
                return self.respond(403, {"error": "Use the local comparison interface."})
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                return self.respond(415, {"error": "Send application/json."})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 8192:
                    raise ValueError("Request body must be 1 to 8192 bytes.")
                data = json.loads(self.rfile.read(size))
                if not isinstance(data, dict):
                    raise ValueError("Request body must be an object.")
                if set(data) - {"prompt", "threshold", "ttl_ms"}:
                    raise ValueError("Only prompt, threshold and ttl_ms may be supplied.")
                result = service.compare(data.get("prompt"), data.get("threshold", 0.9), data.get("ttl_ms", 60000))
                self.respond(200, result)
            except (ValueError, UnicodeError, json.JSONDecodeError) as error:
                self.respond(400, {"error": str(error)})
            except HTTPError as error:
                # Do not echo remote response bodies or credentials.
                self.respond(502, {"error": f"Upstream HTTP {error.code}. Check the server configuration."})
            except (URLError, TimeoutError, OSError):
                self.respond(502, {"error": "Upstream connection failed. Check the configured service."})

    return ThreadingHTTPServer((host, port), Handler)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    server = make_server(args.host, args.port)
    print(f"Comparison interface: http://{args.host}:{server.server_port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()

