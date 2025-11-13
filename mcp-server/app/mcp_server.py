"""
FastAPI application exposing Model Context Protocol over HTTP via /mcp and a minimal LLM agent.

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

Agent endpoints:
- POST /agent/solve
- POST /agent/solve/stream  (SSE)
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
import logging
from collections import deque
from contextlib import asynccontextmanager
from typing import Any, Dict, Optional, List

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from jsonschema import ValidationError
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel

import database.database_manager as dbm
from mcp_tools import TOOLS, validate_args
from config.load_perf import load_performance_profile

"""
═══════════════════════════════════════════════════════════════════════════════
CONFIGURATION
═══════════════════════════════════════════════════════════════════════════════
"""

MCP_PROTOCOL_LATEST = "2025-06-18"

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(level=LOG_LEVEL, format="%(message)s")
log = logging.getLogger("mcp")

TRACE_ENABLED = os.getenv("MCP_TRACE", "1") != "0"
TRACE_MAX = int(os.getenv("MCP_TRACE_MAX", "500"))
_TRACES: deque[dict] = deque(maxlen=TRACE_MAX)

REQ_COUNTER = Counter("http_requests_total", "HTTP requests", ["path", "method", "code"])
LATENCY = Histogram("http_request_seconds", "Request duration seconds", ["path", "method"])
TOOL_CALLS = Counter("mcp_tool_calls_total", "MCP tool calls", ["tool", "status"])
TOOL_LATENCY = Histogram("mcp_tool_duration_seconds", "MCP tool duration (seconds)", ["tool"])

AG_LOG_RAW = os.getenv("AGENT_LOG_MODEL", "0") != "0"
AG_MAX_STEPS = int(os.getenv("AGENT_MAX_STEPS", "2"))
AG_SCHEMA_MAX = int(os.getenv("AGENT_SCHEMA_MAX", "200"))

"""
═══════════════════════════════════════════════════════════════════════════════
APPLICATION INITIALIZATION
═══════════════════════════════════════════════════════════════════════════════
"""

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Lifespan context manager for startup and shutdown events.
    Initializes database access and ensures the read-only LLM DB user exists.
    """
    dbm.ensure_llm_user_with_retry(timeout=180.0, interval=2.0)
    yield


app = FastAPI(lifespan=lifespan)

"""
Configure CORS middleware.
Must be added before application startup.
"""
_CORS_ORIGINS = (
    os.getenv("CORS_ORIGINS", "http://localhost:10124,http://127.0.0.1:10124")
    .split(",")
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in _CORS_ORIGINS if o.strip()] or ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
    allow_credentials=False,
    max_age=86400,
)

"""
═══════════════════════════════════════════════════════════════════════════════
HELPER FUNCTIONS
═══════════════════════════════════════════════════════════════════════════════
"""

def _redact_args(args: Dict[str, Any]) -> Dict[str, Any]:
    """
    Redacts large and sensitive fields for traces.
    """
    max_str = 400
    redact_keys = {"query"}
    out: Dict[str, Any] = {}
    for k, v in (args or {}).items():
        if k in redact_keys and isinstance(v, str):
            out[k] = (v[:max_str] + "...") if len(v) > max_str else v
        elif isinstance(v, str) and len(v) > max_str:
            out[k] = v[:max_str] + "..."
        else:
            out[k] = v
    return out


def _infer_size(result: Dict[str, Any]) -> int:
    """
    Infers a result size from structured arrays when present.
    """
    sc = result.get("structuredContent")
    if isinstance(sc, dict):
        for _, val in sc.items():
            if isinstance(val, list):
                return len(val)
    return 0


def _trace_append(entry: dict) -> None:
    """
    Appends a trace entry and mirrors to stdout for immediate visibility.
    """
    if not TRACE_ENABLED:
        return
    _TRACES.append(entry)
    print("TOOL_TRACE " + json.dumps(entry, separators=(",", ":")), flush=True)

"""
═══════════════════════════════════════════════════════════════════════════════
OPERATIONAL ENDPOINTS
═══════════════════════════════════════════════════════════════════════════════
"""

@app.get("/health")
def health() -> Dict[str, str]:
    """
    Basic liveness check.
    """
    return {"status": "ok"}


@app.get("/metrics")
def metrics() -> PlainTextResponse:
    """
    Prometheus metrics exposition.
    """
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/db/ready")
def db_ready() -> JSONResponse:
    """
    Database readiness for the LLM account.
    """
    ok, detail = dbm.ping_llm()
    if ok:
        return JSONResponse({"ok": True})
    return JSONResponse({"ok": False, "detail": detail}, status_code=503)


@app.get("/traces")
def traces(limit: int = 100) -> JSONResponse:
    """
    Returns recent tool call traces (most recent last).
    """
    limit = max(1, min(limit, TRACE_MAX))
    data = list(_TRACES)[-limit:]
    return JSONResponse({"count": len(data), "limit": limit, "entries": data})


@app.post("/traces/clear")
def traces_clear() -> JSONResponse:
    """
    Clears the in-memory trace buffer.
    """
    _TRACES.clear()
    return JSONResponse({"ok": True, "cleared": True})

"""
═══════════════════════════════════════════════════════════════════════════════
JSON-RPC HELPERS
═══════════════════════════════════════════════════════════════════════════════
"""

def _jsonrpc_result(id_: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    """
    Builds a JSON-RPC result envelope.
    """
    return {"jsonrpc": "2.0", "id": id_, "result": result}


def _jsonrpc_error(
    id_: Any, code: int, message: str, data: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """
    Builds a JSON-RPC error envelope.
    """
    err = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": id_, "error": err}

"""
═══════════════════════════════════════════════════════════════════════════════
MCP ENDPOINT
═══════════════════════════════════════════════════════════════════════════════
"""

@app.post("/mcp")
async def mcp_endpoint(
    req: Request,
    accept: Optional[str] = Header(default="application/json"),
    mcp_version: Optional[str] = Header(default=None, alias="MCP-Protocol-Version"),
) -> JSONResponse:
    """
    MCP JSON-RPC endpoint.
    """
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
            _trace_append({"ts": time.time(), "tool": name, "phase": "start", "args": _redact_args(args)})

            try:
                out = await tool.handler(args)
                if "content" not in out:
                    out["content"] = [{"type": "text", "text": "OK"}]

                dur = time.perf_counter() - start
                size = _infer_size(out)
                ok = not out.get("isError", False)

                TOOL_CALLS.labels(name, "ok" if ok else "error").inc()
                TOOL_LATENCY.labels(name).observe(dur)
                _trace_append(
                    {
                        "ts": time.time(),
                        "tool": name,
                        "phase": "end",
                        "ok": ok,
                        "duration_ms": round(dur * 1000, 2),
                        "size": size,
                    }
                )

                safe = jsonable_encoder(out)
                res = {"content": safe.get("content", [])}
                if "structuredContent" in safe:
                    res["structuredContent"] = safe["structuredContent"]
                if safe.get("isError"):
                    res["isError"] = True
                return JSONResponse(_jsonrpc_result(id_, res))

            except Exception as e:
                dur = time.perf_counter() - start
                TOOL_CALLS.labels(name, "error").inc()
                TOOL_LATENCY.labels(name).observe(dur)
                _trace_append(
                    {
                        "ts": time.time(),
                        "tool": name,
                        "phase": "end",
                        "ok": False,
                        "duration_ms": round(dur * 1000, 2),
                        "error": str(e),
                    }
                )
                res = {"content": [{"type": "text", "text": f"Tool execution error: {e}"}], "isError": True}
                return JSONResponse(_jsonrpc_result(id_, res), status_code=200)

        code_label = "404"
        return JSONResponse(_jsonrpc_error(id_, -32601, f"Method not found: {method}"), status_code=404)

    finally:
        LATENCY.labels("/mcp", "POST").observe(time.perf_counter() - t0)
        REQ_COUNTER.labels("/mcp", "POST", code_label).inc()

"""
═══════════════════════════════════════════════════════════════════════════════
AGENT - DATA MODELS
═══════════════════════════════════════════════════════════════════════════════
"""

class AgentRequest(BaseModel):
    """
    Natural-language request for the agent to fulfill using one or more steps.
    """
    prompt: str
    max_steps: Optional[int] = None

"""
═══════════════════════════════════════════════════════════════════════════════
AGENT - HELPER FUNCTIONS
═══════════════════════════════════════════════════════════════════════════════
"""

_AG_PERF_PROFILE = None


def _get_agent_profile():
    """Load and cache the agent performance profile."""
    global _AG_PERF_PROFILE
    if _AG_PERF_PROFILE is None:
        _AG_PERF_PROFILE = load_performance_profile()
    return _AG_PERF_PROFILE


_ag_llm = None
_ag_lock = asyncio.Lock()

_JSON_ANY_RE = re.compile(r"\{.*\}", re.S)


async def _ag_llm_ensure():
    """
    Lazy-loads the GGUF model with llama-cpp-python in a worker thread.
    """
    global _ag_llm
    if _ag_llm is not None:
        return _ag_llm
    async with _ag_lock:
        if _ag_llm is not None:
            return _ag_llm

        def _load():
            from llama_cpp import Llama
            profile = _get_agent_profile()
            kwargs: Dict[str, Any] = {
                "model_path": profile.model_path,
                "n_ctx": profile.n_ctx,
                "n_threads": profile.n_threads,
                "n_gpu_layers": profile.n_gpu_layers,
                "n_batch": profile.n_batch,
                "use_mlock": profile.use_mlock,
                "use_mmap": profile.use_mmap,
                "verbose": False,
            }
            if profile.chat_format:
                kwargs["chat_format"] = profile.chat_format
            return Llama(**kwargs)

        _ag_llm = await asyncio.to_thread(_load)
        return _ag_llm


def _tools_manifest_for_prompt() -> List[Dict[str, Any]]:
    """
    Returns a compact manifest describing available tools and schemas.
    """
    manifest: List[Dict[str, Any]] = []
    for t in TOOLS.values():
        manifest.append(
            {
                "name": t.name,
                "description": t.description,
                "inputSchema": t.input_schema,
                "outputSchema": t.output_schema,
            }
        )
    return manifest


def _agent_system_text() -> str:
    """
    Returns instruction for the industrial assistant that can answer directly or use tools.
    """
    return (
        "You are an expert in industrial automation, PLCs, SCADA, OPC UA, and Beijer Electronics products.\n\n"
        "When asked a question, ANSWER IT DIRECTLY with useful information.\n"
        "Never respond with greetings like 'How can I help?' - always provide substantive content.\n"
        "If the user just says 'Hello' or asks what you can do, briefly list your capabilities in 2-3 sentences.\n\n"
        "Respond in JSON format:\n"
        '- To answer a question: {"type":"answer","text":"detailed explanation here"}\n'
        '- To query data: {"type":"tool","tool":"get_sensor_readings","arguments":{...}}\n\n'
        "Examples:\n"
        'Q: How does OPC UA work?\n'
        'A: {"type":"answer","text":"OPC UA is an industrial communication protocol that..."}\n\n'
        'Q: Show sensor 1 readings\n'
        'A: {"type":"tool","tool":"get_sensor_readings","arguments":{"sensor_id":1}}\n\n'
        'Q: What can you do?\n'
        'A: {"type":"answer","text":"I can explain industrial automation concepts, query sensor data, check for anomalies, and analyze system performance."}'
    )


def _make_agent_user_text(prompt: str) -> str:
    """
    Returns the user message with just the question and available tools.
    The agent should use tools to discover database structure, not have it pre-loaded.
    Always returns plain text format (never JSON-wrapped).
    """
    # Don't include DB schema at all - let the agent discover it via tools
    # This keeps context small and forces proper tool usage

    if not prompt or not prompt.strip():
        # Return a plain text capability query instead of JSON-wrapped greeting
        return "What can you help me with?"

    return prompt.strip()


def _agent_response_schema() -> Dict[str, Any]:
    """
    Builds a JSON Schema that allows either a direct answer or a tool call.
    """
    tool_options = []
    for t in TOOLS.values():
        tool_options.append(
            {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "type": {"const": "tool"},
                    "tool": {"const": t.name},
                    "arguments": t.input_schema,
                },
                "required": ["type", "tool", "arguments"],
            }
        )

    # Add direct answer option
    tool_options.append({
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "type": {"const": "answer"},
            "text": {"type": "string", "minLength": 1}
        },
        "required": ["type", "text"]
    })

    return {"oneOf": tool_options}


def _ask_model_sync_json(llm, sys_text: str, user_text: str, schema: Dict[str, Any]) -> Dict[str, Any]:
    """
    Calls create_chat_completion with JSON Schema mode and returns the raw dict.
    Falls back to simple JSON mode if schema enforcement fails.
    """
    profile = _get_agent_profile()
    try:
        # Try with schema first
        return llm.create_chat_completion(
            messages=[{"role": "system", "content": sys_text}, {"role": "user", "content": user_text}],
            temperature=profile.temp,
            top_p=profile.top_p,
            max_tokens=profile.max_tokens,
            response_format={"type": "json_object", "schema": schema},
        )
    except Exception as e:
        log.warning("Schema-based generation failed, falling back to simple JSON mode: %s", str(e))
        # Fallback to simple JSON mode without schema
        return llm.create_chat_completion(
            messages=[{"role": "system", "content": sys_text}, {"role": "user", "content": user_text}],
            temperature=profile.temp,
            top_p=profile.top_p,
            max_tokens=profile.max_tokens,
            response_format={"type": "json_object"},
        )


def _extract_json(text: str) -> Optional[Dict[str, Any]]:
    """
    Extracts the first top-level JSON object from text.
    """
    if not text:
        return None
    s = text.strip()
    if s.startswith("```"):
        i = s.find("\n")
        if i != -1:
            s = s[i + 1 :]
        if s.endswith("```"):
            s = s[: -3]
    m = _JSON_ANY_RE.search(s)
    if not m:
        return None
    return json.loads(m.group(0))


async def _agent_one_step(prompt: str) -> Dict[str, Any]:
    """
    Runs a single propose-execute step and returns the execution result with metadata.
    Can return either a direct answer or a tool execution result.
    """
    llm = await _ag_llm_ensure()
    sys_text = _agent_system_text()
    usr_text = _make_agent_user_text(prompt)
    schema = _agent_response_schema()

    # Log before making the call
    log.info("=" * 80)
    log.info("AGENT RECEIVED PROMPT: %r", prompt)
    log.info("USER TEXT LENGTH: %d", len(usr_text))
    log.info("USER TEXT (first 500): %s", usr_text[:500])
    log.info("=" * 80)

    raw = await asyncio.to_thread(_ask_model_sync_json, llm, sys_text, usr_text, schema)
    content = (raw.get("choices") or [{}])[0].get("message", {}).get("content", "") or ""

    # Always log for debugging
    log.info("AGENT RAW RESPONSE: %s", content)
    log.info("=" * 80)

    obj = None
    try:
        obj = json.loads(content)
    except Exception:
        obj = _extract_json(content)

    if not isinstance(obj, dict) or "type" not in obj:
        raise ValueError("no valid JSON response found")

    response_type = obj.get("type")

    # Handle direct answer
    if response_type == "answer":
        text = obj.get("text", "")
        if not text:
            raise ValueError("answer type requires non-empty text field")

        result = {
            "content": [{"type": "text", "text": text}],
            "isError": False
        }
        return {"proposal": {"type": "answer"}, "result": result, "direct_text": text}

    # Handle tool call
    elif response_type == "tool":
        tool_name = obj.get("tool")
        args = obj.get("arguments") or {}

        if not tool_name:
            raise ValueError("tool type requires tool name")
        if tool_name not in TOOLS:
            raise ValueError(f"Unknown tool: {tool_name}")

        tool = TOOLS[tool_name]
        validate_args(tool, args)

        _trace_append({"ts": time.time(), "tool": tool_name, "phase": "start", "args": _redact_args(args), "via": "agent"})
        start = time.perf_counter()
        out = await tool.handler(args)
        dur = time.perf_counter() - start
        ok = not out.get("isError", False)
        TOOL_CALLS.labels(tool_name, "ok" if ok else "error").inc()
        TOOL_LATENCY.labels(tool_name).observe(dur)
        _trace_append(
            {"ts": time.time(), "tool": tool_name, "phase": "end", "ok": ok, "duration_ms": round(dur * 1000, 2), "via": "agent"}
        )

        safe = jsonable_encoder(out)
        return {"proposal": {"type": "tool", "tool": tool_name, "arguments": args}, "result": safe}

    else:
        raise ValueError(f"Unknown response type: {response_type}")

"""
═══════════════════════════════════════════════════════════════════════════════
AGENT - ENDPOINTS
═══════════════════════════════════════════════════════════════════════════════
"""

@app.post("/agent/solve")
async def agent_solve(body: AgentRequest):
    """
    Non-streaming agent that can answer directly or execute one tool step.
    """
    t0 = time.perf_counter()
    code_label = "200"

    # Debug logging at endpoint level
    log.info("=" * 80)
    log.info("ENDPOINT RECEIVED - body.prompt: %r", body.prompt)
    log.info("ENDPOINT RECEIVED - prompt type: %s", type(body.prompt))
    log.info("ENDPOINT RECEIVED - prompt length: %d", len(body.prompt) if body.prompt else 0)
    log.info("=" * 80)

    # Reject empty prompts immediately (should be handled by frontend, but validate here too)
    if not body.prompt or not body.prompt.strip():
        code_label = "400"
        log.warning("REJECTED: Empty prompt received from client")
        return JSONResponse(
            {"ok": False, "error": "Prompt cannot be empty. Please enter a question or request."},
            status_code=400
        )

    try:
        step = await _agent_one_step(body.prompt)

        # Check if it's a direct answer or tool result
        if "direct_text" in step:
            # Direct answer from LLM
            response = {
                "ok": True,
                "type": "answer",
                "text": step["direct_text"],
                "result": step["result"]
            }
            log.info("RESPONSE TYPE: direct answer, text length: %d", len(step["direct_text"]))
            return JSONResponse(response)
        else:
            # Tool execution result
            response = {
                "ok": True,
                "type": "tool",
                "proposal": step["proposal"],
                "result": step["result"]
            }
            log.info("RESPONSE TYPE: tool result, tool: %s", step["proposal"].get("tool"))
            return JSONResponse(response)
    except Exception as e:
        code_label = "400"
        log.error("AGENT ERROR: %s", str(e), exc_info=True)
        return JSONResponse({"ok": False, "error": str(e), "model_output": ""}, status_code=400)
    finally:
        LATENCY.labels("/agent/solve", "POST").observe(time.perf_counter() - t0)
        REQ_COUNTER.labels("/agent/solve", "POST", code_label).inc()


@app.post("/agent/solve/stream")
async def agent_solve_stream(req: Request):
    """
    Streaming SSE agent that emits proposal, tool, size, result, and done events.
    """
    body = await req.json()
    prompt = str(body.get("prompt") or "")
    max_steps = int(body.get("max_steps") or AG_MAX_STEPS)

    async def _gen():
        steps = max(1, max_steps)
        for i in range(steps):
            try:
                step = await _agent_one_step(prompt if i == 0 else "Repeat with next logical step")
                proposal = step["proposal"]
                result = step["result"]
                size = _infer_size(result)

                yield f"event: proposal\ndata: {json.dumps(jsonable_encoder(proposal))}\n\n"
                yield f"event: tool\ndata: {json.dumps(jsonable_encoder(proposal))}\n\n"
                yield f"event: result-size\ndata: {json.dumps({'ok': True, 'size': size})}\n\n"
                yield f"event: result\ndata: {json.dumps(jsonable_encoder(result))}\n\n"
            except Exception as e:
                yield f"event: error\ndata: {json.dumps({'message': str(e)})}\n\n"
                break
        yield f"event: done\ndata: {json.dumps({'ok': True})}\n\n"

    headers = {
        "Cache-Control": "no-cache, no-transform",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
        "Content-Type": "text/event-stream",
    }
    return StreamingResponse(_gen(), headers=headers)
