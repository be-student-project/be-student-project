import asyncio
import inspect
import json
import time
from typing import Any, AsyncIterator, Dict, List, Optional

from fastapi import FastAPI, Header, Request, status
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from jsonschema import ValidationError
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from sqlalchemy import text

import database.database_manager as dbm
from mcp_tools import TOOLS, validate_args
from providers.factory import build_provider


MCP_PROTOCOL_LATEST = "2025-06-18"

app = FastAPI()
PROVIDER = None

REQ_COUNTER = Counter("http_requests_total", "HTTP requests", ["path", "method", "code"])
LATENCY = Histogram("http_request_seconds", "Request duration seconds", ["path", "method"])


@app.on_event("startup")
async def _startup() -> None:
    """
    Initialize the inference provider and ensure the LLM read-only user exists.
    """
    global PROVIDER
    PROVIDER = build_provider()
    try:
        dbm.create_llm_database_user()
    except Exception as e:
        # Intentionally non-fatal: user may already exist.
        print(f"[startup] LLM DB user ensure failed: {e}")


@app.get("/health")
def health() -> Dict[str, str]:
    """
    Liveness probe for the API process.
    """
    return {"status": "ok"}


@app.get("/metrics")
def metrics() -> PlainTextResponse:
    """
    Prometheus metrics endpoint.
    """
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/db/ready")
def db_ready():
    """
    Readiness probe for database connectivity via the LLM read-only engine.
    """
    try:
        with dbm.LLM_ENGINE.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"ok": True}
    except Exception as e:
        return JSONResponse({"ok": False, "detail": str(e)}, status_code=status.HTTP_503_SERVICE_UNAVAILABLE)


def _headers_sse() -> Dict[str, str]:
    """
    Standard headers for server-sent events.
    """
    return {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }


def _extract_tool_calls(first_pass: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Extract OpenAI-style tool_calls from a non-streaming completion.
    """
    choices = first_pass.get("choices") or []
    if not choices:
        return []
    msg = choices[0].get("message") or {}
    return msg.get("tool_calls") or []


def _safe_json_loads(maybe_json: Any) -> Dict[str, Any]:
    """
    Parse a JSON string into a dict or return an empty dict on failure.
    """
    if isinstance(maybe_json, dict):
        return maybe_json
    if isinstance(maybe_json, str):
        try:
            return json.loads(maybe_json)
        except Exception:
            return {}
    return {}


def _format_tool_text(result: Dict[str, Any]) -> str:
    """
    Convert a tool result into a single text payload for a follow-up tool message.
    Prefers text content and appends structured content compactly if present.
    """
    parts: List[str] = []
    content = result.get("content") or []
    for c in content:
        if isinstance(c, dict) and c.get("type") == "text":
            t = c.get("text", "")
            if t:
                parts.append(t)
        elif isinstance(c, str) and c:
            parts.append(c)
    if "structuredContent" in result:
        try:
            parts.append("[structured] " + json.dumps(result["structuredContent"], separators=(",", ":")))
        except Exception:
            parts.append("[structured] " + str(result["structuredContent"]))
    text_payload = "\n".join(p for p in parts if p).strip()
    return text_payload or "OK"


async def _call_tool_by_name(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    """
    Execute a registered tool and return an MCP-style result dict.
    """
    tool = TOOLS.get(name)
    if not tool:
        return {"content": [{"type": "text", "text": f"Unknown tool: {name}"}], "isError": True}
    try:
        validate_args(tool, args)
    except ValidationError as ve:
        return {"content": [{"type": "text", "text": f"Invalid arguments for {name}: {ve}"}], "isError": True}
    try:
        out = await tool.handler(args)
        if "content" not in out:
            out["content"] = [{"type": "text", "text": "OK"}]
        return out
    except Exception as e:
        return {"content": [{"type": "text", "text": f"Tool execution error: {e}"}], "isError": True}


async def _provider_call(
    messages: List[Dict[str, Any]],
    tools: Optional[List[Dict[str, Any]]] = None,
    tool_choice: Optional[str] = None,
    stream: bool = False,
    **extra: Any,
) -> Any:
    """
    Dispatch a chat request to the provider and normalize coroutine/iterator types.
    """
    obj = PROVIDER.chat(messages, tools=tools, tool_choice=tool_choice, stream=stream, **extra)
    if inspect.iscoroutine(obj):
        obj = await obj

    if stream:
        if inspect.isasyncgen(obj) or hasattr(obj, "__aiter__"):
            return obj
        if hasattr(obj, "__iter__"):
            async def _aiter_from_iter(iterable):
                for chunk in iterable:
                    yield chunk
            return _aiter_from_iter(obj)
        async def _oneshot():
            yield json.dumps(obj).encode("utf-8")
        return _oneshot()

    return obj


@app.post("/v1/chat/completions")
async def chat_completions(req: Request):
    """
    OpenAI-compatible chat endpoint with streaming and two-pass tool execution.
    """
    t0 = time.perf_counter()
    status_code = "200"
    try:
        payload: Dict[str, Any] = await req.json()
        messages = payload.get("messages", [])
        tools = payload.get("tools")
        tool_choice = payload.get("tool_choice")
        stream = bool(payload.get("stream", True))

        extra = {k: v for k, v in payload.items() if k not in {"messages", "tools", "tool_choice", "model", "stream"}}

        if not stream:
            data = await _provider_call(messages, tools=tools, tool_choice=tool_choice, stream=False, **extra)
            return JSONResponse(data)

        if not tools or (isinstance(tool_choice, str) and tool_choice == "none"):
            stream_obj = await _provider_call(messages, tools=tools, tool_choice=tool_choice, stream=True, **extra)

            async def _relay():
                async for chunk in stream_obj:
                    yield chunk

            return StreamingResponse(_relay(), media_type="text/event-stream", headers=_headers_sse())

        first_pass = await _provider_call(messages, tools=tools, tool_choice=tool_choice or "auto", stream=False, **extra)
        tool_calls = _extract_tool_calls(first_pass)

        if not tool_calls:
            stream_obj = await _provider_call(messages, tools=tools, tool_choice="none", stream=True, **extra)

            async def _relay_no_tools():
                async for chunk in stream_obj:
                    yield chunk

            return StreamingResponse(_relay_no_tools(), media_type="text/event-stream", headers=_headers_sse())

        follow_msgs = messages[:] + [first_pass["choices"][0]["message"]]
        for tc in tool_calls:
            fn = (tc.get("function") or {})
            name = fn.get("name") or ""
            args = _safe_json_loads(fn.get("arguments"))
            result = await _call_tool_by_name(name, args)
            text_payload = _format_tool_text(result)
            follow_msgs.append(
                {"role": "tool", "tool_call_id": tc.get("id") or "", "name": name, "content": text_payload}
            )

        stream_obj = await _provider_call(follow_msgs, tools=tools, tool_choice="none", stream=True, **extra)

        async def _relay_final():
            yield b'event: status\ndata: {"phase":"final"}\n\n'
            async for chunk in stream_obj:
                yield chunk

        return StreamingResponse(_relay_final(), media_type="text/event-stream", headers=_headers_sse())

    finally:
        LATENCY.labels("/v1/chat/completions", "POST").observe(time.perf_counter() - t0)
        REQ_COUNTER.labels("/v1/chat/completions", "POST", status_code).inc()


def _jsonrpc_result(id_: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    """
    Build a JSON-RPC success envelope.
    """
    return {"jsonrpc": "2.0", "id": id_, "result": result}


def _jsonrpc_error(
    id_: Any, code: int, message: str, data: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """
    Build a JSON-RPC error envelope.
    """
    err = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": id_, "error": err}


@app.post("/mcp")
async def mcp_endpoint(
    req: Request,
    accept: Optional[str] = Header(default="application/json"),
    mcp_version: Optional[str] = Header(default=None, alias="MCP-Protocol-Version"),
):
    """
    Minimal MCP over HTTP (JSON-RPC 2.0).
    Methods:
      • initialize
      • tools/list
      • tools/call
    """
    payload: Dict[str, Any] = await req.json()
    method = payload.get("method")
    id_ = payload.get("id")

    if not method:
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
        result = {"tools": tools_list, "nextCursor": None}
        return JSONResponse(_jsonrpc_result(id_, result))

    if method == "tools/call":
        params = payload.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}

        if name not in TOOLS:
            return JSONResponse(_jsonrpc_error(id_, -32602, f"Unknown tool: {name}"), status_code=400)

        tool = TOOLS[name]
        try:
            validate_args(tool, args)
        except ValidationError as ve:
            return JSONResponse(
                _jsonrpc_error(id_, -32602, f"Invalid arguments for {name}", {"details": str(ve)}), status_code=400
            )

        try:
            out = await tool.handler(args)
            if "content" not in out:
                out["content"] = [{"type": "text", "text": "OK"}]
            result = {"content": out["content"]}
            if "structuredContent" in out:
                result["structuredContent"] = out["structuredContent"]
            if out.get("isError"):
                result["isError"] = True
            return JSONResponse(_jsonrpc_result(id_, result))
        except Exception as e:
            result = {"content": [{"type": "text", "text": f"Tool execution error: {e}"}], "isError": True}
            return JSONResponse(_jsonrpc_result(id_, result), status_code=200)

    return JSONResponse(_jsonrpc_error(id_, -32601, f"Method not found: {method}"), status_code=404)
