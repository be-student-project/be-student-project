import os, sys, time, inspect, json, asyncio
import database.database_manager as dbm
from typing import Any, Dict, Optional, List, AsyncIterator

from fastapi import FastAPI, Request, Header
from fastapi.responses import JSONResponse, StreamingResponse, PlainTextResponse
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
from jsonschema import ValidationError

from mcp_tools import TOOLS, validate_args
MCP_PROTOCOL_LATEST = "2025-06-18"

sys.path.append(os.path.dirname(__file__))
from providers.factory import build_provider

app = FastAPI()
PROVIDER = None

REQ_COUNTER = Counter("http_requests_total", "HTTP requests", ["path", "method", "code"])
LATENCY = Histogram("http_request_seconds", "Request duration seconds", ["path", "method"])


@app.on_event("startup")
async def _startup():
    global PROVIDER
    PROVIDER = build_provider()


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/metrics")
def metrics():
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)


def _headers_sse() -> Dict[str, str]:
    return {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }


# ---------------------------
# Helpers for the two-pass flow
# ---------------------------

def _extract_tool_calls(first_pass: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Best-effort extraction of OpenAI-style tool_calls from the first pass.
    """
    choices = first_pass.get("choices") or []
    if not choices:
        return []
    msg = choices[0].get("message") or {}
    return msg.get("tool_calls") or []

def _safe_json_loads(maybe_json: Any) -> Dict[str, Any]:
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
    Convert MCP tool execution result into a plain text payload for the
    follow-up tool message. We prefer 'content' text-parts and append a
    compact JSON of 'structuredContent' if present.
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
    return "\n".join(p for p in parts if p).strip() or "OK"

async def _call_tool_by_name(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    """
    Execute a tool from the local MCP registry and return an MCP-tool-like result dict.
    Never throws (errors are returned as isError:true + text message).
    """
    tool = TOOLS.get(name)
    if not tool:
        return {
            "content": [{"type": "text", "text": f"Unknown tool: {name}"}],
            "isError": True,
        }
    try:
        validate_args(tool, args)
    except ValidationError as ve:
        return {
            "content": [{"type": "text", "text": f"Invalid arguments for {name}: {ve}"}],
            "isError": True,
        }
    try:
        out = await tool.handler(args)
        if "content" not in out:
            out["content"] = [{"type": "text", "text": "OK"}]
        return out
    except Exception as e:
        return {
            "content": [{"type": "text", "text": f"Tool execution error: {e}"}],
            "isError": True,
        }

async def _provider_call(messages: List[Dict[str, Any]],
                         tools: Optional[List[Dict[str, Any]]] = None,
                         tool_choice: Optional[str] = None,
                         stream: bool = False,
                         **extra) -> Any:
    """
    Thin wrapper around PROVIDER.chat that normalizes coroutine / asyncgen returns.
    Returns dict for non-stream; returns async iterator for stream.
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


# ---------------------------
# OpenAI-compatible endpoint with two-pass tools + streaming
# ---------------------------
@app.post("/v1/chat/completions")
async def chat_completions(req: Request):
    t0 = time.perf_counter()
    status_code = "200"
    try:
        payload: Dict[str, Any] = await req.json()
        messages = payload.get("messages", [])
        tools = payload.get("tools")
        tool_choice = payload.get("tool_choice")
        stream = bool(payload.get("stream", True))

        extra = {k: v for k, v in payload.items()
                 if k not in {"messages", "tools", "tool_choice", "model", "stream"}}

        # Case A: No streaming requested – just forward to provider.
        if not stream:
            data = await _provider_call(messages, tools=tools, tool_choice=tool_choice, stream=False, **extra)
            return JSONResponse(data)

        # Case B: Streaming requested, but no tools involved – just forward.
        if not tools or (isinstance(tool_choice, str) and tool_choice == "none"):
            stream_obj = await _provider_call(messages, tools=tools, tool_choice=tool_choice, stream=True, **extra)
            async def _relay():
                async for chunk in stream_obj:
                    yield chunk
            return StreamingResponse(_relay(), media_type="text/event-stream", headers=_headers_sse())

        # Case C: Streaming + tools (two-pass approach)
        # First pass: non-stream, let the model decide tools
        first_pass = await _provider_call(messages, tools=tools, tool_choice=tool_choice or "auto", stream=False, **extra)
        tool_calls = _extract_tool_calls(first_pass)

        # If no tool calls, do a plain streaming completion now.
        if not tool_calls:
            stream_obj = await _provider_call(messages, tools=tools, tool_choice="none", stream=True, **extra)
            async def _relay_no_tools():
                async for chunk in stream_obj:
                    yield chunk
            return StreamingResponse(_relay_no_tools(), media_type="text/event-stream", headers=_headers_sse())

        # Execute tools in-process (MCP registry), build follow-up messages
        follow_msgs = messages[:] + [first_pass["choices"][0]["message"]]
        for tc in tool_calls:
            fn = (tc.get("function") or {})
            name = fn.get("name") or ""
            args = _safe_json_loads(fn.get("arguments"))
            result = await _call_tool_by_name(name, args)
            text_payload = _format_tool_text(result)
            follow_msgs.append({
                "role": "tool",
                "tool_call_id": tc.get("id") or "",
                "name": name,
                "content": text_payload,
            })

        stream_obj = await _provider_call(follow_msgs, tools=tools, tool_choice="none", stream=True, **extra)

        async def _relay_final():
            pre = b"event: status\ndata: {\"phase\":\"final\"}\n\n"
            yield pre
            async for chunk in stream_obj:
                yield chunk

        return StreamingResponse(_relay_final(), media_type="text/event-stream", headers=_headers_sse())

    finally:
        LATENCY.labels("/v1/chat/completions", "POST").observe(time.perf_counter() - t0)
        REQ_COUNTER.labels("/v1/chat/completions", "POST", status_code).inc()


# ---------------------------
# Minimal JSON-RPC MCP endpoint
#  - initialize
#  - tools/list
#  - tools/call
# ---------------------------
def _jsonrpc_result(id_: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, "result": result}

def _jsonrpc_error(id_: Any, code: int, message: str, data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    err = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": id_, "error": err}

@app.post("/mcp")
async def mcp_endpoint(req: Request,
                       accept: Optional[str] = Header(default="application/json"),
                       mcp_version: Optional[str] = Header(default=None, alias="MCP-Protocol-Version")):
    """
    Minimal MCP HTTP transport (JSON-RPC 2.0) for tools:
      - initialize
      - tools/list
      - tools/call

    The 'tools' contract follows the MCP server/tools spec (names, inputSchema,
    outputSchema, one-shot 'call' with 'content'/optional 'structuredContent').
    """
    payload: Dict[str, Any] = await req.json()
    method = payload.get("method")
    id_ = payload.get("id")

    if not method:
        return JSONResponse(_jsonrpc_error(id_, -32600, "Invalid Request (missing method)"), status_code=400)

    # ---- initialize ----
    if method == "initialize":
        result = {
            "capabilities": {
                "tools": {"listChanged": False}
            },
            "implementation": {
                "name": "beijer-mcp-gateway",
                "version": "0.1.0"
            },
            "meta": {},
            "instructions": "This server exposes database-backed tools for sensors."
        }
        headers = {"MCP-Protocol-Version": MCP_PROTOCOL_LATEST}
        return JSONResponse(_jsonrpc_result(id_, result), headers=headers)

    # ---- tools/list ----
    if method == "tools/list":
        tools_list = [t.as_mcp_dict() for t in TOOLS.values()]
        result = {"tools": tools_list, "nextCursor": None}
        return JSONResponse(_jsonrpc_result(id_, result))

    # ---- tools/call ----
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
            return JSONResponse(_jsonrpc_error(id_, -32602, f"Invalid arguments for {name}", {"details": str(ve)}), status_code=400)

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
            result = {
                "content": [{"type": "text", "text": f"Tool execution error: {e}"}],
                "isError": True
            }
            return JSONResponse(_jsonrpc_result(id_, result), status_code=200)

    # ---- unknown ----
    return JSONResponse(_jsonrpc_error(id_, -32601, f"Method not found: {method}"), status_code=404)

# get the database schema including tables, columns, and types to give context for the LLM to create its queries
def get_database_schema() -> dict:
    try:
        schema = dbm.fetch_db_schema_tables()
        return {
            "success": True,
            "schema": schema,
            "message": f"Retrieved schema for {len(schema)} columns"
        }
    except Exception as e:
        return {
            "success": False,
            "error": str(e),
            "message": "Failed to retrieve database schema"
        }


# send LLM query to database manager and return the result
def execute_select_query(query: str) -> dict:
    try:
        # extra security check: only allow SELECT queries.
        # gives further context to LLM
        query_stripped = query.strip().upper()
        if not query_stripped.startswith("SELECT"):
            return {
                "success": False,
                "error": "Only SELECT queries are allowed",
                "message": "Query must start with SELECT"
            }

        # additional extra security: block dangerous keywords
        dangerous_keywords = ["INSERT", "UPDATE", "DELETE", "DROP", "CREATE", "ALTER", "GRANT", "REVOKE"]
        if any(keyword in query_stripped for keyword in dangerous_keywords):
            return {
                "success": False,
                "error": "Query contains forbidden keywords",
                "message": "Only SELECT queries are allowed"
            }

        data = dbm.llm_select_query(query)
        return {
            "success": True,
            "data": data,
            "row_count": len(data),
            "message": f"Query executed successfully, returned {len(data)} rows"
        }
    except Exception as e:
        return {
            "success": False,
            "error": str(e),
            "message": "Failed to execute query"
        }


# define MCP tools in OpenAI function-calling format
MCP_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_database_schema",
            "description": "Get the complete database schema including all tables, columns, data types, and constraints. Use this to understand what data is available before writing queries.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "execute_select_query",
            "description": "Execute a SELECT query on the database. Only SELECT statements are allowed. Use get_database_schema first to understand the available tables and columns.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "The SQL SELECT query to execute. Must start with SELECT and only query existing tables."
                    }
                },
                "required": ["query"]
            }
        }
    }
]


def execute_mcp_tool(tool_name: str, arguments: dict) -> dict:
    if tool_name == "get_database_schema":
        return get_database_schema()
    elif tool_name == "execute_select_query":
        return execute_select_query(arguments.get("query", ""))
    else:
        return {
            "success": False,
            "error": f"Unknown tool: {tool_name}",
            "message": "Tool not found"
        }
