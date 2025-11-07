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
from jsonschema import ValidationError
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel

import database.database_manager as dbm
from mcp_tools import TOOLS, validate_args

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


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Lifespan context manager for startup and shutdown events.
    Initializes database access and ensures the read-only LLM DB user exists.
    """
    dbm.ensure_llm_user_with_retry(timeout=180.0, interval=2.0)
    yield


app = FastAPI(lifespan=lifespan)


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


class AgentRequest(BaseModel):
    """
    Natural-language request for the agent to fulfill using one or more steps.
    """
    prompt: str
    max_steps: Optional[int] = None


_AG_LLAMA_MODEL = os.getenv("MODEL", "/models/Qwen3-8B-Q4_K_M.gguf")
_AG_TEMP = float(os.getenv("LLM_TEMP", "0.1"))
_AG_TOP_P = float(os.getenv("LLM_TOP_P", "0.9"))
_AG_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "192"))
_AG_N_CTX = int(os.getenv("LLAMACPP_N_CTX", "6144"))
_AG_N_GPU = int(os.getenv("LLAMACPP_N_GPU_LAYERS", "0"))
_AG_THREADS = int(os.getenv("LLAMACPP_N_THREADS", str(os.cpu_count() or 4)))
_AG_CHAT_FORMAT = os.getenv("LLAMA_CHAT_FORMAT", "").strip()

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
            kwargs: Dict[str, Any] = {
                "model_path": _AG_LLAMA_MODEL,
                "n_ctx": _AG_N_CTX,
                "n_threads": _AG_THREADS,
                "n_gpu_layers": _AG_N_GPU,
                "verbose": False,
            }
            if _AG_CHAT_FORMAT:
                kwargs["chat_format"] = _AG_CHAT_FORMAT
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
    Returns instruction that the model must respond with only a single JSON object.
    """
    return (
        "You are a tool-selection controller. "
        "Return a single JSON object only. "
        "No prose, no code fences, no <think>. "
        "Schema: {\"tool\":\"<name>\",\"arguments\":{...}}. "
        "Use exact argument names from the tool's input schema."
    )


def _make_agent_user_text(prompt: str) -> str:
    """
    Returns the user message including a trimmed tool manifest and DB schema hints.
    """
    tools = _tools_manifest_for_prompt()
    try:
        cols = dbm.get_database_schema_tables()
    except Exception:
        cols = []
    cols = cols[: max(1, AG_SCHEMA_MAX)]
    hint = {
        "task": prompt.strip(),
        "tools": tools,
        "db_schema_sample": cols,
        "notes": [
            "For get_sensor_readings, the valid keys are: sensor_id, start, end.",
            "Timestamps must be returned unchanged, do not rename keys.",
        ],
        "return_only_json": True,
    }
    return json.dumps(hint, separators=(",", ":"))


def _agent_response_schema() -> Dict[str, Any]:
    """
    Builds a JSON Schema that constrains the tool choice and arguments per tool.
    """
    one_of = []
    for t in TOOLS.values():
        one_of.append(
            {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "tool": {"const": t.name},
                    "arguments": t.input_schema,
                },
                "required": ["tool", "arguments"],
            }
        )
    return {"oneOf": one_of}


def _ask_model_sync_json(llm, sys_text: str, user_text: str, schema: Dict[str, Any]) -> Dict[str, Any]:
    """
    Calls create_chat_completion with JSON Schema mode and returns the raw dict.
    """
    return llm.create_chat_completion(
        messages=[{"role": "system", "content": sys_text}, {"role": "user", "content": user_text}],
        temperature=_AG_TEMP,
        top_p=_AG_TOP_P,
        max_tokens=_AG_MAX_TOKENS,
        response_format={"type": "json_object", "schema": schema},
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
    """
    llm = await _ag_llm_ensure()
    sys_text = _agent_system_text()
    usr_text = _make_agent_user_text(prompt)
    schema = _agent_response_schema()

    raw = await asyncio.to_thread(_ask_model_sync_json, llm, sys_text, usr_text, schema)
    content = (raw.get("choices") or [{}])[0].get("message", {}).get("content", "") or ""
    if AG_LOG_RAW and content:
        log.info("AGENT_RAW %s", content)

    obj = None
    try:
        obj = json.loads(content)
    except Exception:
        obj = _extract_json(content)

    if not isinstance(obj, dict) or "tool" not in obj or "arguments" not in obj:
        raise ValueError("no JSON object found")

    tool_name = obj["tool"]
    args = obj["arguments"] or {}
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
    return {"proposal": {"tool": tool_name, "arguments": args}, "result": safe}


@app.post("/agent/solve")
async def agent_solve(body: AgentRequest):
    """
    Non-streaming agent that proposes and executes one step.
    """
    t0 = time.perf_counter()
    code_label = "200"
    try:
        step = await _agent_one_step(body.prompt)
        return JSONResponse({"ok": True, "proposal": step["proposal"], "result": step["result"]})
    except Exception as e:
        code_label = "400"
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
