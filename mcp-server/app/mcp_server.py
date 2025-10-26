import os
import sys
import time
import inspect
from typing import Any, Dict, Optional

from fastapi import FastAPI, Request, Header
from fastapi.responses import JSONResponse, StreamingResponse, PlainTextResponse
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
from jsonschema import ValidationError

# Local imports
sys.path.append(os.path.dirname(__file__))
from providers.factory import build_provider
from mcp_tools import TOOLS, validate_args  # your new registry

# ---- Constants ----
MCP_PROTOCOL_LATEST = "2025-06-18"

# ---- App & provider ----
app = FastAPI()
PROVIDER = None

# ---- Metrics ----
REQ_COUNTER = Counter("http_requests_total", "HTTP requests", ["path", "method", "code"])
LATENCY = Histogram("http_request_seconds", "Request duration seconds", ["path", "method"])

# ---- Startup ----
@app.on_event("startup")
async def _startup():
    global PROVIDER
    PROVIDER = build_provider()

# ---- Health & Metrics ----
@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/metrics")
def metrics():
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)

# ---- Helpers ----
def _headers_sse() -> Dict[str, str]:
    return {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }

def _jsonrpc_result(id_: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, "result": result}

def _jsonrpc_error(
    id_: Any,
    code: int,
    message: str,
    data: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    err = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": id_, "error": err}

# =============================================================================
# OpenAI-compatible Chat Completions (pass-through to llama.cpp runtime)
# =============================================================================
@app.post("/v1/chat/completions")
async def chat_completions(req: Request):
    path = "/v1/chat/completions"
    t0 = time.perf_counter()
    try:
        payload: Dict[str, Any] = await req.json()
        messages = payload.get("messages", [])
        tools = payload.get("tools")
        tool_choice = payload.get("tool_choice")
        stream = bool(payload.get("stream", True))
        extra = {k: v for k, v in payload.items()
                 if k not in {"messages", "tools", "tool_choice", "model", "stream"}}

        obj = PROVIDER.chat(messages, tools=tools, tool_choice=tool_choice, stream=stream, **extra)

        if stream:
            # async generator -> SSE
            if inspect.isasyncgen(obj) or hasattr(obj, "__aiter__"):
                async def stream_gen():
                    async for event in obj:
                        yield event
                REQ_COUNTER.labels(path, "POST", "200").inc()
                LATENCY.labels(path, "POST").observe(time.perf_counter() - t0)
                return StreamingResponse(stream_gen(), media_type="text/event-stream", headers=_headers_sse())

            # coroutine -> result (may itself be an asyncgen)
            if inspect.iscoroutine(obj):
                res = await obj
                if inspect.isasyncgen(res) or hasattr(res, "__aiter__"):
                    async def stream_gen2():
                        async for event in res:
                            yield event
                    REQ_COUNTER.labels(path, "POST", "200").inc()
                    LATENCY.labels(path, "POST").observe(time.perf_counter() - t0)
                    return StreamingResponse(stream_gen2(), media_type="text/event-stream", headers=_headers_sse())
                REQ_COUNTER.labels(path, "POST", "200").inc()
                LATENCY.labels(path, "POST").observe(time.perf_counter() - t0)
                return JSONResponse(res)

            # direct object (unlikely in streaming mode, but handle)
            REQ_COUNTER.labels(path, "POST", "200").inc()
            LATENCY.labels(path, "POST").observe(time.perf_counter() - t0)
            return JSONResponse(obj)

        # Non-streaming
        if inspect.iscoroutine(obj):
            data = await obj
        elif inspect.isasyncgen(obj) or hasattr(obj, "__aiter__"):
            async def _collect():
                chunks = []
                async for e in obj:
                    chunks.append(e)
                return {"raw": b"".join(chunks).decode("utf-8", "ignore")}
            data = await _collect()
        else:
            data = obj

        REQ_COUNTER.labels(path, "POST", "200").inc()
        return JSONResponse(data)
    except Exception as e:
        REQ_COUNTER.labels(path, "POST", "500").inc()
        return JSONResponse({"error": str(e)}, status_code=500)
    finally:
        LATENCY.labels(path, "POST").observe(time.perf_counter() - t0)

# =============================================================================
# MCP JSON-RPC endpoint (Tools)
#   - initialize
#   - tools/list
#   - tools/call
# Follows MCP spec (2025-06-18) over HTTP POST with JSON-RPC 2.0 envelopes.
# =============================================================================
@app.post("/mcp")
async def mcp_endpoint(
    req: Request,
    accept: Optional[str] = Header(default="application/json"),
    mcp_version: Optional[str] = Header(default=None, alias="MCP-Protocol-Version"),
):
    path = "/mcp"
    t0 = time.perf_counter()
    try:
        payload: Dict[str, Any] = await req.json()
        method = payload.get("method")
        id_ = payload.get("id")

        if not method:
            REQ_COUNTER.labels(path, "POST", "400").inc()
            return JSONResponse(_jsonrpc_error(id_, -32600, "Invalid Request (missing method)"), status_code=400)

        # ---- initialize: negotiate protocol + declare capabilities ----
        if method == "initialize":
            result = {
                "capabilities": {
                    "tools": {"listChanged": False}
                },
                "implementation": {"name": "beijer-mcp-gateway", "version": "0.1.0"},
                "meta": {},
                "instructions": "This server exposes database-backed tools for sensors.",
            }
            headers = {"MCP-Protocol-Version": MCP_PROTOCOL_LATEST}
            REQ_COUNTER.labels(path, "POST", "200").inc()
            return JSONResponse(_jsonrpc_result(id_, result), headers=headers)

        # ---- tools/list: simple one-page listing ----
        if method == "tools/list":
            tools_list = [t.as_mcp_dict() for t in TOOLS.values()]
            REQ_COUNTER.labels(path, "POST", "200").inc()
            return JSONResponse(_jsonrpc_result(id_, {"tools": tools_list, "nextCursor": None}))

        # ---- tools/call: validate args with JSON Schema, execute, return structured result ----
        if method == "tools/call":
            params = payload.get("params") or {}
            name = params.get("name")
            args = params.get("arguments") or {}

            if name not in TOOLS:
                REQ_COUNTER.labels(path, "POST", "400").inc()
                return JSONResponse(_jsonrpc_error(id_, -32602, f"Unknown tool: {name}"), status_code=400)

            tool = TOOLS[name]
            try:
                validate_args(tool, args)
            except ValidationError as ve:
                REQ_COUNTER.labels(path, "POST", "400").inc()
                return JSONResponse(
                    _jsonrpc_error(id_, -32602, f"Invalid arguments for {name}", {"details": str(ve)}),
                    status_code=400
                )

            try:
                out = await tool.handler(args)
                # Enforce content contract (per MCP tools result)
                if "content" not in out:
                    out["content"] = [{"type": "text", "text": "OK"}]
                result = {"content": out["content"]}
                if "structuredContent" in out:
                    result["structuredContent"] = out["structuredContent"]
                if out.get("isError"):
                    result["isError"] = True

                REQ_COUNTER.labels(path, "POST", "200").inc()
                return JSONResponse(_jsonrpc_result(id_, result))
            except Exception as e:
                # Execution errors are not protocol errors; return isError result.
                result = {
                    "content": [{"type": "text", "text": f"Tool execution error: {e}"}],
                    "isError": True
                }
                REQ_COUNTER.labels(path, "POST", "200").inc()
                return JSONResponse(_jsonrpc_result(id_, result), status_code=200)

        # ---- unknown method ----
        REQ_COUNTER.labels(path, "POST", "404").inc()
        return JSONResponse(_jsonrpc_error(id_, -32601, f"Method not found: {method}"), status_code=404)

    except Exception as e:
        REQ_COUNTER.labels(path, "POST", "500").inc()
        return JSONResponse(_jsonrpc_error(None, -32603, f"Internal error: {e}"), status_code=500)
    finally:
        LATENCY.labels(path, "POST").observe(time.perf_counter() - t0)
