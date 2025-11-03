"""
FastAPI application exposing Model Context Protocol over HTTP via /mcp.

JSON-RPC 2.0 methods:
- initialize
- tools/list
- tools/call

Operational endpoints:
- GET /health
- GET /db/ready
- GET /metrics
- GET /traces
- POST /traces/clear
"""

from __future__ import annotations

import json
import os
import time
import logging
from collections import deque
from typing import Any, Dict, Optional

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from jsonschema import ValidationError
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Histogram,
    generate_latest,
)

import database.database_manager as dbm
from mcp_tools import TOOLS, validate_args

MCP_PROTOCOL_LATEST = "2025-06-18"

# ---------- Logging ----------
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(level=LOG_LEVEL, format="%(message)s")
log = logging.getLogger("mcp")

# ---------- Tracing (ring buffer) ----------
TRACE_ENABLED = os.getenv("MCP_TRACE", "1") != "0"
TRACE_MAX = int(os.getenv("MCP_TRACE_MAX", "500"))
_TRACES: deque[dict] = deque(maxlen=TRACE_MAX)

def _redact_args(args: Dict[str, Any]) -> Dict[str, Any]:
    """Avoid logging huge or sensitive payloads."""
    MAX_STR = 400
    redact_keys = {"query"}  # add keys here if needed
    out: Dict[str, Any] = {}
    for k, v in (args or {}).items():
        if k in redact_keys and isinstance(v, str):
            out[k] = (v[:MAX_STR] + "...") if len(v) > MAX_STR else v
        elif isinstance(v, str) and len(v) > MAX_STR:
            out[k] = v[:MAX_STR] + "..."
        else:
            out[k] = v
    return out

def _infer_size(result: Dict[str, Any]) -> int:
    """Rough size: count items in structured arrays when present."""
    sc = result.get("structuredContent")
    if isinstance(sc, dict):
        for key, val in sc.items():
            if isinstance(val, list):
                return len(val)
    return 0

def _trace_append(entry: dict) -> None:
    if not TRACE_ENABLED:
        return
    _TRACES.append(entry)
    # immediate terminal visibility:
    print("TOOL_TRACE " + json.dumps(entry, separators=(",", ":")), flush=True)

# ---------- Metrics ----------
REQ_COUNTER = Counter("http_requests_total", "HTTP requests", ["path", "method", "code"])
LATENCY = Histogram("http_request_seconds", "Request duration seconds", ["path", "method"])
TOOL_CALLS = Counter("mcp_tool_calls_total", "MCP tool calls", ["tool", "status"])
TOOL_LATENCY = Histogram("mcp_tool_duration_seconds", "MCP tool duration (seconds)", ["tool"])

app = FastAPI()

# Note: FastAPI recommends lifespan context over on_event; you can migrate later if you prefer.
# See FastAPI docs on lifespan deprecations.  (This app keeps on_event for now.)
@app.on_event("startup")
async def _startup() -> None:
    dbm.ensure_llm_user_with_retry(timeout=180.0, interval=2.0)

@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok"}

@app.get("/metrics")
def metrics() -> PlainTextResponse:
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)

@app.get("/db/ready")
def db_ready() -> JSONResponse:
    ok, detail = dbm.ping_llm()
    if ok:
        return JSONResponse({"ok": True})
    return JSONResponse({"ok": False, "detail": detail}, status_code=503)

@app.get("/traces")
def traces(limit: int = 100) -> JSONResponse:
    """Return recent tool call traces (most recent last)."""
    limit = max(1, min(limit, TRACE_MAX))
    data = list(_TRACES)[-limit:]
    return JSONResponse({"count": len(data), "limit": limit, "entries": data})

@app.post("/traces/clear")
def traces_clear() -> JSONResponse:
    _TRACES.clear()
    return JSONResponse({"ok": True, "cleared": True})

def _jsonrpc_result(id_: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, "result": result}

def _jsonrpc_error(id_: Any, code: int, message: str, data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    err = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": id_, "error": err}

@app.post("/mcp")
async def mcp_endpoint(
    req: Request,
    accept: Optional[str] = Header(default="application/json"),
    mcp_version: Optional[str] = Header(default=None, alias="MCP-Protocol-Version"),
) -> JSONResponse:
    t0 = time.perf_counter()
    code_label = "200"
    try:
        payload: Dict[str, Any] = await req.json()
        method = payload.get("method")
        id_ = payload.get("id")

        if not method:
            code_label = "400"
            return JSONResponse(_jsonrpc_error(id_, -32600, "Invalid Request (missing method)"), status_code=400)

        if method == "initialize":
            result = {
                "capabilities": {"tools": {"listChanged": False}},
                "implementation": {"name": "beijer-mcp-gateway", "version": "0.1.0"},
                "meta": {},
                "instructions": "This server exposes database-backed tools for sensors.",
            }
            headers = {"MCP-Protocol-Version": MCP_PROTOCOL_LATEST}
            return JSONResponse(_jsonrpc_result(id_, result), headers=headers)

        if method == "tools/list":
            tools_list = [t.as_mcp_dict() for t in TOOLS.values()]
            return JSONResponse(_jsonrpc_result(id_, {"tools": tools_list, "nextCursor": None}))

        if method == "tools/call":
            params = payload.get("params") or {}
            name = params.get("name")
            args = params.get("arguments") or {}
            if name not in TOOLS:
                code_label = "400"
                return JSONResponse(_jsonrpc_error(id_, -32602, f"Unknown tool: {name}"), status_code=400)

            tool = TOOLS[name]
            try:
                validate_args(tool, args)
            except ValidationError as ve:
                code_label = "400"
                return JSONResponse(
                    _jsonrpc_error(id_, -32602, f"Invalid arguments for {name}", {"details": str(ve)}),
                    status_code=400,
                )

            start = time.perf_counter()
            redacted = _redact_args(args)
            _trace_append({"ts": time.time(), "tool": name, "phase": "start", "args": redacted})

            try:
                out = await tool.handler(args)
                if "content" not in out:
                    out["content"] = [{"type": "text", "text": "OK"}]

                dur = time.perf_counter() - start
                size = _infer_size(out)
                ok = not out.get("isError", False)

                TOOL_CALLS.labels(name, "ok" if ok else "error").inc()
                TOOL_LATENCY.labels(name).observe(dur)
                _trace_append({
                    "ts": time.time(),
                    "tool": name,
                    "phase": "end",
                    "ok": ok,
                    "duration_ms": round(dur * 1000, 2),
                    "size": size,
                })

                res = {"content": out["content"]}
                if "structuredContent" in out:
                    res["structuredContent"] = out["structuredContent"]
                if out.get("isError"):
                    res["isError"] = True
                return JSONResponse(_jsonrpc_result(id_, res))

            except Exception as e:
                dur = time.perf_counter() - start
                TOOL_CALLS.labels(name, "error").inc()
                TOOL_LATENCY.labels(name).observe(dur)
                _trace_append({
                    "ts": time.time(),
                    "tool": name,
                    "phase": "end",
                    "ok": False,
                    "duration_ms": round(dur * 1000, 2),
                    "error": str(e),
                })
                res = {"content": [{"type": "text", "text": f"Tool execution error: {e}"}], "isError": True}
                return JSONResponse(_jsonrpc_result(id_, res), status_code=200)

        code_label = "404"
        return JSONResponse(_jsonrpc_error(id_, -32601, f"Method not found: {method}"), status_code=404)

    finally:
        LATENCY.labels("/mcp", "POST").observe(time.perf_counter() - t0)
        REQ_COUNTER.labels("/mcp", "POST", code_label).inc()
