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
"""
from __future__ import annotations
import time
from typing import Any, Dict, Optional
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from jsonschema import ValidationError
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

import database.database_manager as dbm
from mcp_tools import TOOLS, validate_args

MCP_PROTOCOL_LATEST = "2025-06-18"

REQ_COUNTER = Counter("http_requests_total", "HTTP requests", ["path", "method", "code"])
LATENCY = Histogram("http_request_seconds", "Request duration seconds", ["path", "method"])

@asynccontextmanager
async def lifespan(app: FastAPI):
    dbm.ensure_llm_user_with_retry(timeout=180.0, interval=2.0)
    yield

app = FastAPI(lifespan=lifespan)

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
            headers = {"MCP-Protocol-Version": mcp_version or MCP_PROTOCOL_LATEST}
            result = {
                "capabilities": {"tools": {"listChanged": False}},
                "implementation": {"name": "beijer-mcp-gateway", "version": "0.1.0"},
                "meta": {"protocolVersion": headers["MCP-Protocol-Version"]},
                "instructions": "This server exposes database-backed tools for sensors and an LLM-backed explain_anomaly tool.",
            }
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
            try:
                out = await tool.handler(args)
                if "content" not in out:
                    out["content"] = [{"type": "text", "text": "OK"}]
                res = {"content": out["content"]}
                if "structuredContent" in out:
                    res["structuredContent"] = out["structuredContent"]
                if out.get("isError"):
                    res["isError"] = True
                return JSONResponse(_jsonrpc_result(id_, res))
            except Exception as e:
                res = {"content": [{"type": "text", "text": f"Tool execution error: {e}"}], "isError": True}
                return JSONResponse(_jsonrpc_result(id_, res), status_code=200)

        code_label = "404"
        return JSONResponse(_jsonrpc_error(id_, -32601, f"Method not found: {method}"), status_code=404)

    finally:
        LATENCY.labels("/mcp", "POST").observe(time.perf_counter() - t0)
        REQ_COUNTER.labels("/mcp", "POST", code_label).inc()
