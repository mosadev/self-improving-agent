"""Authenticated local HTTP API and static dashboard for the Agent Factory.

Standard-library implementation; binds loopback only and requires bearer-token
authentication for every API route. Use a real TLS reverse proxy and security
review before any external exposure.
"""
from __future__ import annotations

import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import threading
from time import monotonic
from urllib.parse import urlsplit

from .engine import EngineError, execute
from .registry import AgentStore, StoreError
from .specs import AgentSpec, SpecError

_AGENT_RE = re.compile(r"^[a-z][a-z0-9-]{2,63}$")

DASHBOARD = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Self-Improving Agent Factory</title>
<style>
:root{font-family:system-ui,sans-serif;color:#152438;background:#f4f6f9}
main{max-width:860px;margin:48px auto;padding:24px;background:white;border-radius:14px}
input,textarea,button{font:inherit;padding:10px;margin:8px 0;width:100%;box-sizing:border-box}
button{background:#1c5d89;color:white;border:0;border-radius:6px;cursor:pointer}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#edf1f5;padding:15px;border-radius:8px}
label{display:block;margin-top:12px}
</style></head><body><main><h1>Agent Factory</h1>
<p>Authenticated local dashboard. Token remains in this page only, not in browser storage.</p>
<label>API access token<input type="password" id="token" autocomplete="off"></label>
<button id="list">List agents</button>
<label>Agent ID<input id="agent" value="engineering-checker"></label>
<label>Task<input id="task" value="Calculate 12 * 1000"></label>
<label>Optional calculator expression<input id="expr" value="12*1000"></label>
<button id="run">Run task (mock/offline)</button>
<h2>Result</h2><pre id="output">Ready.</pre>
<script>
"use strict";
const $ = id => document.getElementById(id);
async function request(path, method, body) {
  const headers = {"Authorization":"Bearer "+$("token").value};
  if(body !== undefined) headers["Content-Type"] = "application/json";
  const res = await fetch(path,{method,headers,body:body === undefined ? undefined : JSON.stringify(body)});
  const obj = await res.json();
  $("output").textContent = JSON.stringify(obj,null,2);
}
$("list").addEventListener("click",()=>request("/api/agents","GET").catch(e=>$("output").textContent=String(e)));
$("run").addEventListener("click",()=>request("/api/agents/"+encodeURIComponent($("agent").value)+"/run","POST",
  {input:$("task").value,expression:$("expr").value || null,unit:"1"})
  .catch(e=>$("output").textContent=String(e)));
</script></main></body></html>"""


class AgentHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, address: tuple[str, int], *, store: AgentStore, token: str):
        if address[0] not in ("127.0.0.1", "::1", "localhost"):
            raise ValueError("API service only binds loopback; use an authenticated TLS proxy")
        if len(token) < 24:
            raise ValueError("API token must contain at least 24 characters")
        self.store = store
        self.token = token
        self._request_limits = {}
        self._limit_lock = threading.Lock()
        self._total_requests = 0
        super().__init__(address, AgentHandler)


class AgentHandler(BaseHTTPRequestHandler):
    server: AgentHTTPServer
    protocol_version = "HTTP/1.0"  # Explicitly close unauthenticated POST bodies; no request pipelining

    def log_message(self, format: str, *args) -> None:
        # Do not log credentials, prompts, paths or query strings.
        return

    def _headers(self, status: int, content_type: str, length: int) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                         "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers()

    def _json(self, status: int, obj: object) -> None:
        data = json.dumps(obj, ensure_ascii=False).encode()
        self._headers(status, "application/json; charset=utf-8", len(data))
        self.wfile.write(data)

    def _authenticated(self) -> bool:
        value = self.headers.get("Authorization", "")
        return hmac.compare_digest(value, "Bearer " + self.server.token)

    def _read_json(self) -> dict:
        length = self.headers.get("Content-Length", "")
        if not length.isdigit() or not 0 < int(length) <= 16_384:
            raise ValueError("Content-Length must be between 1 and 16384")
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            raise ValueError("JSON body required")
        obj = json.loads(self.rfile.read(int(length)))
        if not isinstance(obj, dict):
            raise ValueError("JSON object required")
        return obj

    def _admit(self) -> bool:
        # Per-process secondary rate limit; reverse proxy must enforce an
        # independent edge limit for remote clients and distributed traffic.
        address = self.client_address[0]
        now = monotonic()
        with self.server._limit_lock:
            timestamps = [t for t in self.server._request_limits.get(address, []) if now - t < 60]
            if len(timestamps) >= 60:
                self.server._request_limits[address] = timestamps
                return False
            timestamps.append(now)
            self.server._request_limits[address] = timestamps
            self.server._total_requests += 1
        return True

    def _dispatch(self, method: str) -> None:
        if not self._admit():
            self._json(429, {"error": "rate_limit_exceeded"})
            return
        # Reject cross-origin POSTs even if browsers happen to carry a token.
        if method == "POST":
            origin = self.headers.get("Origin")
            if origin is not None:
                expected = os.getenv("AGENT_ALLOWED_ORIGIN", "")
                local_origin = "http://" + self.headers.get("Host", "")
                if origin != local_origin and (not expected or origin != expected):
                    self._json(403, {"error": "origin_rejected"})
                    return
        path = urlsplit(self.path).path
        if method == "GET" and path == "/health":
            self._json(200, {"status": "ok"})
            return
        if method == "GET" and path == "/":
            data = DASHBOARD.encode()
            self._headers(200, "text/html; charset=utf-8", len(data))
            self.wfile.write(data)
            return
        if not self._authenticated():
            self._json(401, {"error": "unauthorized"})
            return
        try:
            if method == "GET" and path == "/api/agents":
                agents = []
                if self.server.store.root.is_dir():
                    for folder in sorted(self.server.store.root.iterdir()):
                        if folder.is_dir() and _AGENT_RE.fullmatch(folder.name) and (folder / "state.json").exists():
                            agents.append({"id": folder.name, **self.server.store.state(folder.name)})
                self._json(200, {"agents": agents})
                return
            if method == "POST" and path == "/api/agents":
                spec = AgentSpec.from_dict(self._read_json())
                revision = self.server.store.create(spec)
                self._json(201, {"agent_id": spec.id, "revision": revision})
                return
            match = re.fullmatch(r"/api/agents/([a-z][a-z0-9-]{2,63})(?:/(run))?", path)
            if match:
                agent_id, action = match.groups()
                manifest = self.server.store.get(agent_id)
                if method == "GET" and action is None:
                    self._json(200, manifest)
                    return
                if method == "POST" and action == "run":
                    raw = self._read_json()
                    if set(raw) - {"input", "expression", "unit"}:
                        raise ValueError("Unexpected task fields")
                    if not isinstance(raw.get("input"), str) or len(raw["input"]) > 4000:
                        raise ValueError("Invalid task input")
                    task = {"input": raw["input"]}
                    if raw.get("expression") is not None:
                        task["calculator_expression"] = raw["expression"]
                        task["expected_unit"] = raw.get("unit", "1")
                    spec = AgentSpec.from_dict(manifest["spec"])
                    if spec.provider != "mock":
                        raise ValueError("HTTP service permits mock/offline execution only")
                    result = execute(spec, task, prompt=manifest["prompt"])
                    self._json(200, result.as_dict())
                    return
            self._json(404, {"error": "not_found"})
        except StoreError as exc:
            self._json(404, {"error": "not_found"})
        except (SpecError, EngineError, ValueError, TypeError, KeyError, json.JSONDecodeError):
            self._json(400, {"error": "invalid_request"})
        except OSError:
            self._json(503, {"error": "storage_unavailable"})

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def do_PUT(self) -> None:
        self._json(405, {"error": "method_not_allowed"})

    def do_DELETE(self) -> None:
        self._json(405, {"error": "method_not_allowed"})


def serve(*, state_dir: str = ".agent-factory", port: int = 8787,
          token: str | None = None) -> None:
    secret = token if token is not None else os.getenv("AGENT_FACTORY_TOKEN", "")
    if not 1 <= port <= 65535:
        raise ValueError("Invalid HTTP port")
    server = AgentHTTPServer(("127.0.0.1", port), store=AgentStore(state_dir), token=secret)
    print(f"Agent Factory local dashboard: http://127.0.0.1:{port}/")
    try:
        server.serve_forever()
    finally:
        server.server_close()
