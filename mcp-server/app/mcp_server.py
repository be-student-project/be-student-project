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
"""

from __future__ import annotations

import os
import json
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import FastAPI, Header, Request, Query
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

# ---- Prometheus ----
REQ_COUNTER = Counter("http_requests_total", "HTTP requests", ["path", "method", "code"])
LATENCY     = Histogram("http_request_seconds", "Request duration seconds", ["path", "method"])
TOOL_CALLS  = Counter("mcp_tool_calls_total", "MCP tool calls", ["name", "status"])

# ---- Tracing (last N MCP calls kept in memory) ----
TRACE_ENABLED = os.getenv("MCP_TRACE", "0").strip() == "1"
TRACES_MAXLEN = int(os.getenv("MCP_TRACES_MAX", "200"))
TRACES: "deque[dict]" = deque(maxlen=TRACES_MAXLEN)

def _trace_push(entry: dict) -> None:
    if TRACE_ENABLED:
        TRACES.appendleft(entry)

# ---- FastAPI lifespan ----

from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app: FastAPI):
    dbm.ensure_llm_user_with_retry(timeout=180.0, interval=2.0)
    yield

app = FastAPI(lifespan=lifespan)

# ---- Operational ----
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
def traces(limit: int = Query(default=50, ge=1, le=1000)) -> JSONResponse:
    """
    Return recent MCP tool invocations.
    Each entry: { ts, name, ms, ok, args, error? }
    Enabled only when MCP_TRACE=1.
    """
    if not TRACE_ENABLED:
        return JSONResponse({"enabled": False, "traces": []})
    out = list(TRACES)[:limit]
    return JSONResponse({"enabled": True, "traces": out})

# ---- JSON-RPC helpers ----
def _jsonrpc_result(id_: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, "result": result}

def _jsonrpc_error(id_: Any, code: int, message: str, data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    err = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": id_, "error": err}

# ---- MCP endpoint ----
@app.post("/mcp")
async def mcp_endpoint(
    req: Request,
    accept: Optional[str] = Header(default="application/json"),
    mcp_version: Optional[str] = Header(default=None, alias="MCP-Protocol-Version"),
) -> JSONResponse:
    t0_total = time.perf_counter()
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
                TOOL_CALLS.labels(name, "bad_args").inc()
                return JSONResponse(
                    _jsonrpc_error(id_, -32602, f"Invalid arguments for {name}", {"details": str(ve)}),
                    status_code=400,
                )

            t0 = time.perf_counter()
            try:
                out = await tool.handler(args)
                ms = int((time.perf_counter() - t0) * 1000)
                TOOL_CALLS.labels(name, "ok").inc()

                if "content" not in out:
                    out["content"] = [{"type": "text", "text": "OK"}]
                res = {"content": out["content"]}
                if "structuredContent" in out:
                    res["structuredContent"] = out["structuredContent"]
                if out.get("isError"):
                    res["isError"] = True

                _trace_push({
                    "ts": datetime.now(timezone.utc).isoformat(),
                    "name": name,
                    "ms": ms,
                    "ok": not out.get("isError", False),
                    "args": args,
                })
                return JSONResponse(_jsonrpc_result(id_, res))
            except Exception as e:
                ms = int((time.perf_counter() - t0) * 1000)
                TOOL_CALLS.labels(name, "error").inc()
                _trace_push({
                    "ts": datetime.now(timezone.utc).isoformat(),
                    "name": name,
                    "ms": ms,
                    "ok": False,
                    "args": args,
                    "error": str(e),
                })
                res = {"content": [{"type": "text", "text": f"Tool execution error: {e}"}], "isError": True}
                return JSONResponse(_jsonrpc_result(id_, res), status_code=200)

        code_label = "404"
        return JSONResponse(_jsonrpc_error(id_, -32601, f"Method not found: {method}"), status_code=404)

    finally:
        LATENCY.labels("/mcp", "POST").observe(time.perf_counter() - t0_total)
        REQ_COUNTER.labels("/mcp", "POST", code_label).inc()
