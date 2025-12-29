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

Advisor endpoint:
- POST /advisor/suggest

This module also configures structured logging for agent and advisor activity.
Requests, tool invocations, answers, and errors are logged both to container
stdout and, when enabled, to a bind-mounted log file on the host.

On startup, the agent can optionally perform a lightweight warmup sequence.
The warmup loads the local LLM and performs a minimal completion so that the
first external request is served without long initialization delays.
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
from typing import Any, Dict, Optional, List, Tuple

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from jsonschema import ValidationError
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel

import database.database_manager as dbm
from tools import TOOLS, validate_args
from config.load_perf import load_performance_profile

from recorder import start_background_recorder, stop_background_recorder

# Add parent directory to path for insight-backend imports
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

# Prefer importing canonical severity implementation; fall back to a local
# implementation if import fails (this keeps mcp_server resilient in dev
# and test environments where insight-backend package may not be importable).
try:
    from insight_backend.explanation.severity import calculate_anomaly_severity  # type: ignore
except Exception:
    def calculate_anomaly_severity(score: float, threshold: float) -> int:
        """
        Fallback implementation (identical behavior to the canonical function).
        """
        if threshold <= 0:
            return 1
        ratio = score / threshold
        if ratio < 1.05:
            return 1
        elif ratio < 1.5:
            return 2
        else:
            return 3

"""
═══════════════════════════════════════════════════════════════════════════════
CONFIGURATION
═══════════════════════════════════════════════════════════════════════════════
"""

MCP_PROTOCOL_LATEST = "2025-06-18"

LOG_LEVEL_NAME = os.getenv("LOG_LEVEL", "INFO").upper()
LOG_LEVEL = getattr(logging, LOG_LEVEL_NAME, logging.INFO)

logging.basicConfig(
    level=LOG_LEVEL,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)

logging.getLogger("opcua").setLevel(logging.WARNING)

log = logging.getLogger("mcp.agent")

TRACE_ENABLED = os.getenv("MCP_TRACE", "1") != "0"
TRACE_MAX = int(os.getenv("MCP_TRACE_MAX", "500"))
_TRACES: deque[dict] = deque(maxlen=TRACE_MAX)

REQ_COUNTER = Counter("http_requests_total", "HTTP requests", ["path", "method", "code"])
LATENCY = Histogram("http_request_seconds", "Request duration seconds", ["path", "method"])
TOOL_CALLS = Counter("mcp_tool_calls_total", "MCP tool calls", ["tool", "status"])
TOOL_LATENCY = Histogram("mcp_tool_duration_seconds", "MCP tool duration (seconds)", ["tool"])

AG_LOG_RAW = os.getenv("AGENT_LOG_MODEL", "0") != "0"
AG_MAX_STEPS = int(os.getenv("AGENT_MAX_STEPS", "10"))
AG_SCHEMA_MAX = int(os.getenv("AGENT_SCHEMA_MAX", "200"))

AGENT_LOGGING_ENABLED = os.getenv("AGENT_LOGGING_ENABLED", "true").lower() == "true"
AGENT_LOG_PATH = os.getenv("AGENT_LOG_PATH", "/logs/agent.log")

AGENT_WARMUP_ENABLED = os.getenv("AGENT_WARMUP_ENABLED", "true").lower() == "true"

# Global state for background initialization
_db_ready = False
_warmup_complete = False

if AGENT_LOGGING_ENABLED:
    try:
        log_dir = os.path.dirname(AGENT_LOG_PATH)
        if log_dir:
            os.makedirs(log_dir, exist_ok=True)
        file_handler = logging.FileHandler(AGENT_LOG_PATH, encoding="utf-8")
        file_handler.setLevel(logging.INFO)
        file_handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
        )
        log.addHandler(file_handler)
    except Exception as e:
        logging.getLogger("mcp.agent").error(
            "agent_logging_configuration_failed error=%s", str(e)
        )

"""
═══════════════════════════════════════════════════════════════════════════════
APPLICATION INITIALIZATION
═══════════════════════════════════════════════════════════════════════════════
"""


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Lifespan context manager for startup and shutdown events.

    Initializes database access and ensures the read-only LLM DB user exists
    before serving requests. When warmup is enabled, the agent model is loaded
    and a minimal completion is executed so that the first external prompt can
    be answered without incurring long initialization latency.
    """
    global _db_ready, _warmup_complete

    # Start background tasks immediately without blocking request handling
    try:
        start_background_recorder()
        log.info("recorder.started")
    except Exception as e:
        log.error("recorder.start_failed error=%s", str(e))

    # Start warmup tasks in background
    warmup_task = None
    if AGENT_WARMUP_ENABLED:
        async def _complete_warmup():
            global _warmup_complete
            try:
                await _agent_warmup()
                _warmup_complete = True
                log.info("agent.warmup.background_complete")
            except Exception as e:
                log.error("agent.warmup.background_error message=%s", str(e), exc_info=True)

        warmup_task = asyncio.create_task(_complete_warmup())

    # Start database initialization in background
    async def _complete_db_init():
        global _db_ready
        try:
            await asyncio.to_thread(dbm.ensure_llm_user_with_retry, 180.0, 2.0)
            _db_ready = True
            log.info("database.init.background_complete")
        except Exception as e:
            log.error("database.init.background_error message=%s", str(e), exc_info=True)

    db_task = asyncio.create_task(_complete_db_init())

    yield

    # Cleanup on shutdown
    stop_background_recorder()
    if warmup_task and not warmup_task.done():
        warmup_task.cancel()
    if db_task and not db_task.done():
        db_task.cancel()


app = FastAPI(lifespan=lifespan)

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
    Redact large or sensitive fields in tool arguments for trace and log output.

    Long string values are truncated and specific keys such as SQL queries can
    be shortened to avoid leaking excessive detail in logs.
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
    Infer a result size from structured arrays when present.

    Returns the length of the first list found under structuredContent, or zero
    when no such list is present.
    """
    sc = result.get("structuredContent")
    if isinstance(sc, dict):
        for _, val in sc.items():
            if isinstance(val, list):
                return len(val)
    return 0


def _trace_append(entry: dict) -> None:
    """
    Append a trace entry and mirror it to stdout.

    The trace buffer is an in-memory ring with bounded size used for quick
    inspection via the /traces endpoint, while mirroring lines to stdout keeps
    them visible in container logs.
    """
    if not TRACE_ENABLED:
        return
    _TRACES.append(entry)
    print("TOOL_TRACE " + json.dumps(entry, separators=(",", ":")), flush=True)


def _tool_schema_defaults(schema: Dict[str, Any]) -> Dict[str, Any]:
    """
    Build a minimal argument object that satisfies required fields.

    This helper uses simple type-based defaults and is intended to reduce
    brittle coupling between internal calls and tool schema evolution.
    """
    if not isinstance(schema, dict):
        return {}

    props = schema.get("properties") or {}
    required = schema.get("required") or []
    out: Dict[str, Any] = {}

    for key in required:
        spec = props.get(key) or {}
        typ = spec.get("type")
        if isinstance(typ, list):
            typ = typ[0] if typ else None
        if typ == "string":
            out[key] = ""
        elif typ == "number":
            out[key] = 0.0
        elif typ == "integer":
            out[key] = 0
        elif typ == "boolean":
            out[key] = False
        elif typ == "array":
            out[key] = []
        elif typ == "object":
            out[key] = {}
        else:
            out[key] = ""
    return out


async def _call_tool_internal(tool_name: str, overrides: Dict[str, Any]) -> Dict[str, Any]:
    """
    Call a registered MCP tool internally and return its output.

    The call is schema-validated. Missing required fields are populated with
    minimal defaults, while overrides provide the desired arguments.
    """
    if tool_name not in TOOLS:
        raise ValueError(f"Unknown tool: {tool_name}")

    tool = TOOLS[tool_name]
    base = _tool_schema_defaults(tool.input_schema or {})
    base.update(overrides or {})

    validate_args(tool, base)
    start = time.perf_counter()

    _trace_append(
        {
            "ts": time.time(),
            "tool": tool_name,
            "phase": "start",
            "args": _redact_args(base),
            "via": "advisor_prefetch",
        }
    )

    try:
        out = await tool.handler(base)
    finally:
        dur = time.perf_counter() - start
        ok = True
        try:
            ok = not bool(out.get("isError", False))  # type: ignore[name-defined]
        except Exception:
            ok = True
        TOOL_CALLS.labels(tool_name, "ok" if ok else "error").inc()
        TOOL_LATENCY.labels(tool_name).observe(dur)
        _trace_append(
            {
                "ts": time.time(),
                "tool": tool_name,
                "phase": "end",
                "ok": ok,
                "duration_ms": round(dur * 1000, 2),
                "via": "advisor_prefetch",
            }
        )

    return jsonable_encoder(out)


def _tool_output_to_context_text(tool_name: str, out: Dict[str, Any]) -> str:
    """
    Convert a tool output into compact context text for the advisor prompt.

    The advisor prompt should not embed extremely large payloads. This function
    prioritizes textual content and lightly includes structured content when
    it appears small.
    """
    if not isinstance(out, dict):
        return ""

    parts: List[str] = []
    content = out.get("content") or []
    if isinstance(content, list):
        texts = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"]
        texts = [t for t in texts if isinstance(t, str) and t.strip()]
        if texts:
            joined = "\n".join(texts).strip()
            if len(joined) > 1600:
                joined = joined[:1600] + "..."
            parts.append(joined)

    structured = out.get("structuredContent")
    if isinstance(structured, dict):
        try:
            blob = json.dumps(structured, separators=(",", ":"), ensure_ascii=False)
            if len(blob) <= 1400:
                parts.append("structuredContent=" + blob)
        except Exception:
            pass

    prefix = f"[{tool_name}]"
    body = "\n".join(parts).strip()
    if not body:
        return prefix + " (no content)"
    return prefix + "\n" + body


"""
═══════════════════════════════════════════════════════════════════════════════
OPERATIONAL ENDPOINTS
═══════════════════════════════════════════════════════════════════════════════
"""


@app.get("/health")
def health() -> Dict[str, str]:
    """
    Basic liveness check for container orchestration and health monitoring.
    """
    return {"status": "ok"}


@app.get("/metrics")
def metrics() -> PlainTextResponse:
    """
    Prometheus metrics exposition endpoint.

    Exposes HTTP request counters, latency histograms, and tool-call metrics.
    """
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/warmup/status")
def warmup_status() -> JSONResponse:
    """
    Check the status of background initialization tasks.
    """
    global _db_ready, _warmup_complete

    return JSONResponse({
        "database_ready": _db_ready,
        "warmup_complete": _warmup_complete,
        "ready": _db_ready  # Consider ready when DB is ready, warmup is optional
    })


@app.get("/traces")
def traces(limit: int = 100) -> JSONResponse:
    """
    Return recent tool call traces.

    Traces are ordered from oldest to newest and limited by both the provided
    limit parameter and the configured maximum buffer length.
    """
    limit = max(1, min(limit, TRACE_MAX))
    data = list(_TRACES)[-limit:]
    return JSONResponse({"count": len(data), "limit": limit, "entries": data})


@app.post("/traces/clear")
def traces_clear() -> JSONResponse:
    """
    Clear the in-memory trace buffer and return confirmation.

    This does not affect Prometheus metrics or persisted logs.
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
    Build a JSON-RPC result envelope for a successful call.
    """
    return {"jsonrpc": "2.0", "id": id_, "result": result}


def _jsonrpc_error(
    id_: Any, code: int, message: str, data: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """
    Build a JSON-RPC error envelope for a failed call.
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
    MCP JSON-RPC endpoint implementing initialize, tools/list, and tools/call.

    Requests and responses follow the MCP JSON-RPC 2.0 conventions and expose
    the tool registry defined in mcp_tools.
    """
    t0 = time.perf_counter()
    code_label = "200"
    try:
        payload: Dict[str, Any] = await req.json()
        method = payload.get("method")
        id_ = payload.get("id")

        if not method:
            code_label = "400"
            return JSONResponse(
                _jsonrpc_error(id_, -32600, "Invalid Request (missing method)"),
                status_code=400,
            )

        log.info(
            "mcp.request method=%s params=%s",
            method,
            json.dumps(_redact_args(payload.get("params") or {}), separators=(",", ":")),
        )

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
            return JSONResponse(
                _jsonrpc_result(id_, {"tools": tools_list, "nextCursor": None})
            )

        if method == "tools/call":
            params = payload.get("params") or {}
            name = params.get("name")
            args = params.get("arguments") or {}
            if name not in TOOLS:
                code_label = "400"
                return JSONResponse(
                    _jsonrpc_error(id_, -32602, f"Unknown tool: {name}"),
                    status_code=400,
                )

            tool = TOOLS[name]
            try:
                validate_args(tool, args)
            except ValidationError as ve:
                code_label = "400"
                return JSONResponse(
                    _jsonrpc_error(
                        id_,
                        -32602,
                        f"Invalid arguments for {name}",
                        {"details": str(ve)},
                    ),
                    status_code=400,
                )

            start = time.perf_counter()
            _trace_append(
                {
                    "ts": time.time(),
                    "tool": name,
                    "phase": "start",
                    "args": _redact_args(args),
                }
            )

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
                res = {
                    "content": [
                        {
                            "type": "text",
                            "text": f"Tool execution error: {e}",
                        }
                    ],
                    "isError": True,
                }
                return JSONResponse(_jsonrpc_result(id_, res), status_code=200)

        code_label = "404"
        return JSONResponse(
            _jsonrpc_error(id_, -32601, f"Method not found: {method}"),
            status_code=404,
        )

    finally:
        LATENCY.labels("/mcp", "POST").observe(time.perf_counter() - t0)
        REQ_COUNTER.labels("/mcp", "POST", code_label).inc()


"""
═══════════════════════════════════════════════════════════════════════════════
AGENT & ADVISOR - DATA MODELS
═══════════════════════════════════════════════════════════════════════════════
"""


class AgentRequest(BaseModel):
    """
    Natural-language request for the agent to fulfill using one or more steps.

    The prompt field contains the user question or instruction. The optional
    max_steps allows the caller to control the number of propose/execute steps
    for streaming scenarios.
    """

    prompt: str
    max_steps: Optional[int] = None


class AdvisorRequest(BaseModel):
    """
    Structured anomaly payload for the advisor profile.

    The advisor receives anomaly metadata and feature scores from an upstream
    detector and must return a small, safe set of parameter suggestions.
    """

    equipment_id: str
    anomaly_type: str
    score: float
    threshold: float
    per_feature: Dict[str, float]
    recent: Optional[Dict[str, float]] = None


"""
═══════════════════════════════════════════════════════════════════════════════
AGENT & ADVISOR - SHARED LLM HELPERS
═══════════════════════════════════════════════════════════════════════════════
"""

_AG_PERF_PROFILE = None

def _truncate_text(s: str, max_len: int) -> str:
    """
    Truncate text to a bounded length for prompt safety.
    """
    if not s:
        return ""
    if len(s) <= max_len:
        return s
    return s[: max_len - 3] + "..."


def _compact_tool_feedback_for_agent(
    tool_name: str, args: Dict[str, Any], result: Dict[str, Any]
) -> str:
    """
    Build a compact, model-friendly summary of a tool call result.

    The goal is to preserve key fields while staying within tight context
    budgets for smaller models (e.g., Qwen 8B).
    """
    safe = jsonable_encoder(result or {})
    is_error = bool(safe.get("isError", False))
    structured = safe.get("structuredContent")
    content = safe.get("content", [])

    err_text = ""
    if isinstance(content, list):
        parts = []
        for c in content:
            if isinstance(c, dict) and c.get("type") == "text":
                t = c.get("text", "")
                if t:
                    parts.append(t)
        err_text = "\n".join(parts)

    payload: Dict[str, Any] = {
        "tool": tool_name,
        "args": _redact_args(args or {}),
        "isError": is_error,
    }

    if is_error:
        payload["errorText"] = _truncate_text(err_text, 4000)
        return json.dumps(payload, separators=(",", ":"))

    if isinstance(structured, dict):
        payload["structuredContent"] = structured
        return _truncate_text(json.dumps(payload, separators=(",", ":")), 120000)

    if err_text:
        payload["text"] = _truncate_text(err_text, 4000)
        return json.dumps(payload, separators=(",", ":"))

    payload["note"] = "OK"
    return json.dumps(payload, separators=(",", ":"))


def _ask_model_sync_json_messages(
    llm, messages: List[Dict[str, str]], schema: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Call create_chat_completion with JSON Schema mode using an explicit message list.

    Mirrors _ask_model_sync_json behavior but allows multi-turn agent state.
    """
    profile = _get_agent_profile()
    try:
        return llm.create_chat_completion(
            messages=messages,
            temperature=profile.temp,
            top_p=profile.top_p,
            max_tokens=profile.max_tokens,
            response_format={"type": "json_object", "schema": schema},
        )
    except Exception as e:
        log.warning("agent.schema_mode_fallback reason=%s", str(e))
        return llm.create_chat_completion(
            messages=messages,
            temperature=profile.temp,
            top_p=profile.top_p,
            max_tokens=profile.max_tokens,
            response_format={"type": "json_object"},
        )


def _get_agent_profile():
    """
    Load and cache the agent performance profile.

    Returns the configured performance profile describing model path, context
    window, GPU and threading configuration, and decoding parameters.
    """
    global _AG_PERF_PROFILE
    if _AG_PERF_PROFILE is None:
        _AG_PERF_PROFILE = load_performance_profile()
    return _AG_PERF_PROFILE


_ag_llm = None
_ag_lock = asyncio.Lock()
_AG_MAX_CONCURRENT = int(os.getenv("AGENT_MAX_CONCURRENT", "1"))
_ag_semaphore = asyncio.Semaphore(_AG_MAX_CONCURRENT)


class LlmBusyError(Exception):
    def __init__(self, kind: str, queue_pos: int) -> None:
        self.kind = kind
        self.queue_pos = queue_pos
        super().__init__(f"LLM busy (kind={kind}, position={queue_pos})")


_LL_QUEUE_LOCK = asyncio.Lock()
_LL_ACTIVE = 0
_LL_WAITING = 0

@asynccontextmanager
async def llm_slot(kind: str, queue_is_inf: bool) -> None:
    """
    Context manager for LLM concurrency control.

    If queue_is_inf is True (e.g. advisor), the caller can always wait its turn.
    If queue_is_inf is False (e.g. agent), the caller can only queue if no other caller is waiting.
    """
    global _LL_ACTIVE, _LL_WAITING

    is_waiting = False
    is_active = False

    try:
        async with _LL_QUEUE_LOCK:
            if _LL_ACTIVE < _AG_MAX_CONCURRENT:
                _LL_ACTIVE += 1
                is_active = True
            else:
                if not queue_is_inf and _LL_WAITING >= 1:
                    pos = _LL_WAITING + 1
                    raise LlmBusyError(kind=kind, queue_pos=pos)

                _LL_WAITING += 1
                is_waiting = True

        async with _ag_semaphore:
            if is_waiting:
                async with _LL_QUEUE_LOCK:
                    _LL_WAITING -= 1
                    is_waiting = False
                    _LL_ACTIVE += 1
                    is_active = True

            try:
                yield
            finally:
                if is_active:
                    async with _LL_QUEUE_LOCK:
                        _LL_ACTIVE -= 1
                        is_active = False

    finally:
        if is_active or is_waiting:
            async with _LL_QUEUE_LOCK:
                if is_active:
                    _LL_ACTIVE -= 1
                if is_waiting:
                    _LL_WAITING -= 1


_JSON_ANY_RE = re.compile(r"\{.*\}", re.S)


async def _ag_llm_ensure():
    """
    Lazily load the GGUF model with llama-cpp-python in a worker thread.

    The model is loaded once per process using the configured performance
    profile. Subsequent calls reuse the same model instance.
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


async def _agent_warmup():
    """
    Perform an optional warmup of the agent model during application startup.

    The warmup ensures that the local LLM is loaded into memory and performs
    a minimal completion so that subsequent external requests do not incur the
    full initialization latency. Failures are logged but do not prevent the
    application from starting.
    """
    t0 = time.perf_counter()
    log.info("agent.warmup.start")
    llm = await _ag_llm_ensure()
    profile = _get_agent_profile()

    try:
        async with llm_slot(kind="warmup", queue_is_inf=False):
            await asyncio.to_thread(
                llm.create_chat_completion,
                messages=[
                    {"role": "system", "content": "You are a warmup assistant."},
                    {"role": "user", "content": "Reply with OK."},
                ],
                temperature=0.0,
                top_p=1.0,
                max_tokens=min(profile.max_tokens, 8),
            )
        dur = time.perf_counter() - t0
        log.info("agent.warmup.success duration=%.2fs", dur)
    except Exception as e:
        dur = time.perf_counter() - t0
        log.warning(
            "agent.warmup.inference_failed duration=%.2fs message=%s",
            dur,
            str(e),
        )


def _tools_manifest_for_prompt() -> List[Dict[str, Any]]:
    """
    Return a compact manifest describing available tools and JSON schemas.

    The manifest is used to condition the agent about tool capabilities without
    embedding full database schemas into the prompt.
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
    Build system instructions for the industrial assistant agent.

    The instructions define answer and tool modes, provide examples for tool
    selection, and describe how to format responses as JSON objects that either
    call tools or return direct answers.
    """
    tools_list = []
    for t in TOOLS.values():
        tools_list.append(f"- {t.name}: {t.description}")

    tools_desc = "\n".join(tools_list)

    return (
        "You are an expert in industrial automation, PLCs, SCADA, OPC UA, and Beijer Electronics products.\n\n"
        "RESPONSE MODES:\n"
        "1. ANSWER MODE: Use when explaining concepts, providing information, or the user asks general questions\n"
        "2. TOOL MODE: Use when the user asks for specific data, wants to list/query database information, or needs real-time values\n\n"
        "Available tools:\n"
        f"{tools_desc}\n\n"
        "TOOL SELECTION RULES:\n"
        "- To list ALL sensors: use list_sensors (no arguments)\n"
        "- To get details of ONE sensor: use get_sensor with sensor_id\n"
        "- To get readings from ONE sensor: use get_sensor_readings with sensor_id\n"
        "- To discover database structure: use get_database_schema_tables\n"
        "- To run custom queries: use select_query with SQL\n"
        "- To explain concepts: use answer mode, NOT tools\n\n"
        "Respond in JSON format:\n"
        '- Answer mode: {"type":"answer","text":"detailed explanation here"}\n'
        '- Tool mode: {"type":"tool","tool":"tool_name","arguments":{...}}\n\n'
        "EXAMPLES:\n"
        'Q: How does OPC UA work?\n'
        'A: {"type":"answer","text":"OPC UA (Open Platform Communications Unified Architecture) is an industrial communication protocol..."}\n\n'
        'Q: What sensors can you find?\n'
        'A: {"type":"tool","tool":"list_sensors","arguments":{}}\n\n'
        'Q: Show me sensor 1 readings\n'
        'A: {"type":"tool","tool":"get_sensor_readings","arguments":{"sensor_id":1}}\n\n'
        'Q: What tables are in the database?\n'
        'A: {"type":"tool","tool":"get_database_schema_tables","arguments":{}}\n\n'
        'Q: What can you do?\n'
        'A: {"type":"answer","text":"I can explain industrial automation concepts, list and query sensor data, analyze readings, check database schema, and run custom SQL queries for analysis."}\n\n'
        'Q: List all sensors\n'
        'A: {"type":"tool","tool":"list_sensors","arguments":{}}\n\n'
        'Q: What is a PLC?\n'
        'A: {"type":"answer","text":"A PLC (Programmable Logic Controller) is an industrial computer used for automation..."}\n\n'
        "IMPORTANT: When users ask to find, list, or discover items, use the appropriate listing tool.\n"
        "When they ask conceptual questions, answer directly. Never use tools for explanations.\n\n"
        "QUERY REFINEMENT:\n"
        "- If a user provides a technical term like 'ion_fault_suspected', search for natural language keywords like 'ionization', 'ion fault', or 'static'.\n"
        "- Do not search for exact snake_case error codes in the manual unless explicitly asked.\n\n"
        "STRICT FORMATTING RULES:\n"
        "- Do NOT use emojis anywhere in your response (e.g., ❌, ⏳, 🛠, 📦).\n"
        "- Do NOT use markdown bolding or lists in the 'text' field of JSON responses.\n\n"
        "FAIL-SAFE:\n"
        "- If a tool returns no results, do NOT retry the exact same arguments.\n"
        "- You MUST change your query (e.g., broader search) or answer that you found nothing."
    )


def _make_agent_user_text(prompt: str) -> str:
    """
    Prepare the user message passed to the LLM.

    The function strips whitespace, avoids embedding database schema details,
    and falls back to a generic capability question when the prompt is empty.
    """
    if not prompt or not prompt.strip():
        return "What can you help me with?"
    return prompt.strip()


def _format_tool_result_as_text(
    tool_name: str, result: Dict[str, Any], args: Dict[str, Any]
) -> str:
    """
    Convert a tool execution result into human-readable text for the UI.

    The formatter inspects structuredContent where available, adds contextual
    introductions, and truncates long outputs to keep responses readable.
    """
    if result.get("isError"):
        content = result.get("content", [])
        error_msgs = [c.get("text", "") for c in content if c.get("type") == "text"]
        return f"I encountered an error: {' '.join(error_msgs)}"

    structured = result.get("structuredContent", {})

    if tool_name == "list_sensors" and "sensors" in structured:
        sensors = structured["sensors"]
        if not sensors:
            return "I searched the database and found no sensors in the system."

        lines = [f"Here are all the sensors I found in the system ({len(sensors)} total):"]
        lines.append("")
        for sensor in sensors:
            sid = sensor.get("sensor_id", "?")
            name = sensor.get("sensor_name", "Unknown")
            loc = sensor.get("location", "N/A")
            typ = sensor.get("sensor_type", "N/A")
            lines.append(f"  • Sensor {sid}: {name}")
            lines.append(f"    Type: {typ} | Location: {loc}")
        return "\n".join(lines)

    if tool_name == "get_sensor_readings" and "readings" in structured:
        readings = structured["readings"]
        sensor_id = args.get("sensor_id", "?")

        if not readings:
            return (
                f"I found no readings for sensor {sensor_id}. "
                f"The sensor may not have recorded any data yet."
            )

        start = args.get("start")
        end = args.get("end")
        time_context = ""
        if start and end:
            time_context = f" between {start} and {end}"
        elif start:
            time_context = f" from {start} onwards"
        elif end:
            time_context = f" up to {end}"

        lines = [f"Here are the readings for sensor {sensor_id}{time_context}:"]

        lines.append(f"Total readings: {len(readings)}")
        lines.append("")

        for i, reading in enumerate(readings[:10]):
            ts = reading.get("timestamp", "?")
            val = reading.get("value", "?")
            unit = reading.get("unit", "")
            lines.append(f"  {i + 1}. {ts}: {val} {unit}")

        if len(readings) > 10:
            lines.append("")
            lines.append(
                f"  ... and {len(readings) - 10} more readings (showing first 10)"
            )
        return "\n".join(lines)

    if tool_name == "get_database_schema_tables" and "table_columns" in structured:
        tables = structured["table_columns"]
        if not tables:
            return (
                "The database appears to be empty or I do not have access "
                "to view its structure."
            )

        lines = [f"Here is the database structure I found ({len(tables)} tables):"]
        lines.append("")
        for table in tables:
            tname = table.get("table_name", "?")
            cols = table.get("columns", [])
            lines.append(f"  📊 {tname} ({len(cols)} columns):")
            for col in cols[:5]:
                cname = col.get("column_name", "?")
                ctype = col.get("data_type", "?")
                lines.append(f"      • {cname} ({ctype})")
            if len(cols) > 5:
                lines.append(f"      ... and {len(cols) - 5} more columns")
            lines.append("")
        return "\n".join(lines)

    if tool_name == "select_query" and "query_result" in structured:
        rows = structured["query_result"]
        query = args.get("query", "your query")

        if not rows:
            return f"Your query returned no results:\n\n  {query}"

        lines = ["Here are the results from your query:"]
        lines.append(f"Query: {query}")
        lines.append(f"Results: {len(rows)} row(s)")
        lines.append("")

        if rows:
            headers = list(rows[0].keys())
            lines.append(f"  Columns: {', '.join(headers)}")
            lines.append("")
            for i, row in enumerate(rows[:5]):
                lines.append(f"  Row {i + 1}:")
                for key, val in row.items():
                    lines.append(f"    {key}: {val}")
                lines.append("")
            if len(rows) > 5:
                lines.append(
                    f"  ... and {len(rows) - 5} more rows (showing first 5)"
                )
        return "\n".join(lines)

    if tool_name == "explain_anomaly":
        content = result.get("content", [])
        text_parts = [c.get("text", "") for c in content if c.get("type") == "text"]
        if text_parts:
            equipment_id = args.get("equipment_id", "the equipment")
            intro = (
                f"Here is my analysis of the anomaly detected on {equipment_id}:\n\n"
            )
            return intro + "\n".join(text_parts)

    content = result.get("content", [])
    text_parts = [c.get("text", "") for c in content if c.get("type") == "text"]
    if text_parts:
        return "Here is what I found:\n\n" + "\n".join(text_parts)

    return (
        f"I executed the tool '{tool_name}' and received this data:\n\n"
        f"{json.dumps(structured or result, indent=2)}"
    )


def _agent_response_schema() -> Dict[str, Any]:
    """
    Build a JSON Schema that allows either a direct answer or a tool call.

    The schema is passed to the LLM in structured-output mode so that model
    responses can be parsed deterministically as JSON objects.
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

    tool_options.append(
        {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "type": {"const": "answer"},
                "text": {"type": "string", "minLength": 1},
            },
            "required": ["type", "text"],
        }
    )

    return {"oneOf": tool_options}


def _ask_model_sync_json(
    llm, sys_text: str, user_text: str, schema: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Call create_chat_completion with JSON Schema mode and return the raw dict.

    If schema-constrained output fails, the function falls back to simple JSON
    mode without explicit schema enforcement while preserving other settings.
    """
    profile = _get_agent_profile()
    try:
        return llm.create_chat_completion(
            messages=[
                {"role": "system", "content": sys_text},
                {"role": "user", "content": user_text},
            ],
            temperature=profile.temp,
            top_p=profile.top_p,
            max_tokens=profile.max_tokens,
            response_format={"type": "json_object", "schema": schema},
        )
    except Exception as e:
        log.warning(
            "agent.schema_mode_fallback reason=%s",
            str(e),
        )
        return llm.create_chat_completion(
            messages=[
                {"role": "system", "content": sys_text},
                {"role": "user", "content": user_text},
            ],
            temperature=profile.temp,
            top_p=profile.top_p,
            max_tokens=profile.max_tokens,
            response_format={"type": "json_object"},
        )


def _extract_json(text: str) -> Optional[Dict[str, Any]]:
    """
    Extract the first top-level JSON object from text if present.

    The function strips optional fenced code blocks and searches for the first
    brace-delimited JSON object, returning None when parsing fails.
    """
    if not text:
        return None
    s = text.strip()
    if s.startswith("```"):
        i = s.find("\n")
        if i != -1:
            s = s[i + 1 :]
        if s.endswith("```"):
            s = s[:-3]
    m = _JSON_ANY_RE.search(s)
    if not m:
        return None
    return json.loads(m.group(0))


"""
═══════════════════════════════════════════════════════════════════════════════
AGENT - CORE LOGIC
═══════════════════════════════════════════════════════════════════════════════
"""


async def _agent_one_step(prompt: str) -> Dict[str, Any]:
    """
    Run a single propose-execute step and return the execution result.

    The result may represent a direct natural-language answer or the outcome of
    a tool execution. All steps are logged with concise summaries of prompts,
    tool choices, and generated answers.
    """
    llm = await _ag_llm_ensure()
    sys_text = _agent_system_text()
    usr_text = _make_agent_user_text(prompt)
    schema = _agent_response_schema()

    log.info(
        "agent.request prompt=%s",
        usr_text,
    )

    async with llm_slot(kind="agent", queue_is_inf=False):
        raw = await asyncio.to_thread(_ask_model_sync_json, llm, sys_text, usr_text, schema)

    content = (raw.get("choices") or [{}])[0].get("message", {}).get("content", "") or ""

    if AGENT_LOGGING_ENABLED or AG_LOG_RAW:
        log.info("agent.response.raw content=%s", content)

    obj: Optional[Dict[str, Any]] = None
    try:
        obj = json.loads(content)
    except Exception:
        obj = _extract_json(content)

    if not isinstance(obj, dict) or "type" not in obj:
        raise ValueError("no valid JSON response found")

    response_type = obj.get("type")

    if response_type == "answer":
        text = obj.get("text", "")
        if not text:
            raise ValueError("answer type requires non-empty text field")
        log.info("agent.answer text=%s", text)
        result = {
            "content": [{"type": "text", "text": text}],
            "isError": False,
        }
        return {"proposal": {"type": "answer"}, "result": result, "direct_text": text}

    if response_type == "tool":
        tool_name = obj.get("tool")
        args = obj.get("arguments") or {}
        if not tool_name:
            raise ValueError("tool type requires tool name")
        if tool_name not in TOOLS:
            raise ValueError(f"Unknown tool: {tool_name}")

        redacted = _redact_args(args)
        log.info(
            "agent.tool_call name=%s args=%s",
            tool_name,
            json.dumps(redacted, separators=(",", ":")),
        )

        tool = TOOLS[tool_name]
        validate_args(tool, args)

        _trace_append(
            {
                "ts": time.time(),
                "tool": tool_name,
                "phase": "start",
                "args": redacted,
                "via": "agent",
            }
        )
        start = time.perf_counter()
        out = await tool.handler(args)
        dur = time.perf_counter() - start
        ok = not out.get("isError", False)
        TOOL_CALLS.labels(tool_name, "ok" if ok else "error").inc()
        TOOL_LATENCY.labels(tool_name).observe(dur)
        _trace_append(
            {
                "ts": time.time(),
                "tool": tool_name,
                "phase": "end",
                "ok": ok,
                "duration_ms": round(dur * 1000, 2),
                "via": "agent",
            }
        )

        safe = jsonable_encoder(out)
        return {
            "proposal": {"type": "tool", "tool": tool_name, "arguments": args},
            "result": safe,
        }

    raise ValueError(f"Unknown response type: {response_type}")


"""
═══════════════════════════════════════════════════════════════════════════════
ADVISOR - CORE LOGIC
═══════════════════════════════════════════════════════════════════════════════
"""


def _advisor_severity(score: float, threshold: float) -> str:
    """
    Classify anomaly severity from score and threshold ratio.
    
    Returns string severity for advisor suggestions:
    - "none": score < threshold (no anomaly)
    - "low": threshold <= score < 1.05 * threshold
    - "moderate": 1.05 * threshold <= score < 1.5 * threshold  
    - "high": score >= 1.5 * threshold
    - "unknown": invalid threshold
    """
    if threshold <= 0:
        return "unknown"
    if score < threshold:
        return "none"
    ratio = score / threshold
    if ratio < 1.05:
        return "low"
    if ratio < 1.5:
        return "moderate"
    return "high"


def _advisor_response_schema() -> Dict[str, Any]:
    """
    JSON schema for the advisor suggestion structured output.

    The advisor must return a single object describing one or more parameter
    adjustments and/or operator actions.
    """
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "equipment_id": {"type": "string"},
            "anomaly_type": {"type": "string"},
            "severity": {"type": "string"},
            "analysis": {"type": "string"},
            "suggestions": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "title": {"type": "string"},
                        "short_text": {"type": "string"},
                        "actions": {"type": "array", "items": {"type": "string"}},
                        "target_tag": {"type": "string"},
                        "mode": {"type": "string", "enum": ["relative", "absolute"]},
                        "adjustment": {"type": "number"},
                    },
                    "required": ["title", "short_text", "actions"],
                },
            },
        },
        "required": ["equipment_id", "anomaly_type", "severity", "analysis", "suggestions"],
    }


def _advisor_system_text() -> str:
    """
    Build system instructions for the advisor profile.

    The advisor is focused on anomaly handling and parameter suggestions for
    converting and winding equipment rather than generic Q&A.
    """
    return (
        "You are an industrial automation expert for web handling, converting, and winding machines.\n"
        "You receive structured anomaly information plus context snippets from a machine manual search and a tool-based anomaly explanation.\n"
        "Your job is to propose safe, realistic operator guidance and small, conservative parameter adjustments.\n\n"
        "OUTPUT FORMAT (very important):\n"
        "Respond ONLY with a single JSON object, no markdown and no extra commentary, matching this schema:\n"
        "{\n"
        '  \"equipment_id\": \"<same equipment id as input>\",\n'
        '  \"anomaly_type\": \"<same anomaly_type as input>\",\n'
        '  \"severity\": \"none|low|moderate|high|critical|unknown\",\n'
        '  \"analysis\": \"<2-3 sentences explaining what is happening and why>\",\n'
        "  \"suggestions\": [\n"
        "    {\n"
        '      \"title\": \"<short title>\",\n'
        '      \"short_text\": \"<1-3 sentences, operator-facing>\",\n'
        '      \"actions\": [\"<bullet action>\", \"<bullet action>\"]\n'
        "      ,\"target_tag\": \"<optional parameter tag>\",\n"
        '      \"mode\": \"relative\" | \"absolute\",\n'
        "      \"adjustment\": <number>\n"
        "    }\n"
        "  ]\n"
        "}\n\n"
        "GUIDELINES:\n"
        "- The user message includes 'Severity bucket: <value>'. Copy that value into the 'severity' field.\n"
        "- Prefer 1-3 suggestions. Keep them specific to the current anomaly_type.\n"
        "- If you propose a parameter change, prefer mode=\"relative\" with conservative step sizes.\n"
        "- Do not propose extreme changes or unsafe actions.\n"
        "- Always include 'actions' as a short checklist; keep each action short.\n"
        "- Do not use emojis in text fields.\n\n"
        "PARAMETER BIAS BY anomaly_type:\n"
        "- lane_drift_suspected: prefer AxisInfeedNip, WaitOffset, SpeedOffset. Start with small deltas.\n"
        "- registration_issue_suspected: prefer WaitOffset, TapeLength.\n"
        "- ion_fault_suspected: prioritize checks/actions for ionization status; if adjusting, prefer SpeedOffset small reductions.\n"
        "- winder_slip_suspected: prefer ChuckSpeedRPM, ChuckSpeedMMs, OnRollPosMMs with small deltas.\n"
        "- sensor_stuck_suspected: focus on verification actions; avoid aggressive tuning.\n"
        "- bayesian_optimization: analyze current setpoints and suggest parameter adjustments to optimize performance. Always include target_tag, mode, and adjustment fields. Use mode=\"relative\" for conservative changes (±1-5%). Focus on parameters that affect throughput and stability.\n\n"
        "STEP SIZE EXAMPLES (relative):\n"
        "- WaitOffset: ±0.1 to ±0.5\n"
        "- SpeedOffset: ±0.5 to ±2.0\n"
        "- AxisInfeedNip: ±0.05 to ±0.2\n"
        "- ChuckSpeedRPM/MMs: ±0.5% to ±2%\n"
    )


def _make_advisor_user_text(
    req: AdvisorRequest,
    manual_ctx: str,
    explain_ctx: str,
) -> str:
    """
    Prepare the advisor-specific user message with anomaly context.

    The payload includes severity bucket, ratio, top contributing features,
    recent tag values, and pre-fetched tool context.
    """
    per = {str(k): float(v) for k, v in (req.per_feature or {}).items()}
    recent = {str(k): float(v) for k, v in (req.recent or {}).items()}
    severity = _advisor_severity(req.score, req.threshold)
    ratio = (req.score / req.threshold) if req.threshold > 0 else 0.0

    top_items = sorted(per.items(), key=lambda kv: abs(kv[1]), reverse=True)[:5]
    top_lines = [f"- {name}: {value:.4f}" for name, value in top_items]

    manual_snip = manual_ctx.strip()
    explain_snip = explain_ctx.strip()

    if len(manual_snip) > 2500:
        manual_snip = manual_snip[:2500] + "..."
    if len(explain_snip) > 2500:
        explain_snip = explain_snip[:2500] + "..."

    return (
        f"Equipment id: {req.equipment_id}\n"
        f"Anomaly type: {req.anomaly_type}\n"
        f"Anomaly score: {req.score:.6f}\n"
        f"Detection threshold: {req.threshold:.6f}\n"
        f"Score/threshold ratio: {ratio:.3f}\n"
        f"Severity bucket: {severity}\n"
        "\n"
        "Top contributing features (name: score):\n"
        + ("\n".join(top_lines) if top_lines else "none\n")
        + "\n\n"
        f"All per-feature scores (JSON): {json.dumps(per, separators=(',', ':'))}\n"
        f"Recent tag values (JSON, may be empty): {json.dumps(recent, separators=(',', ':'))}\n"
        "\n"
        "Context: manual_search (prioritize sections tagged by anomaly_type):\n"
        + (manual_snip if manual_snip else "(no manual context returned)")
        + "\n\n"
        "Context: explain_anomaly tool output:\n"
        + (explain_snip if explain_snip else "(no explain_anomaly output returned)")
        + "\n\n"
        "Using this information, propose safe suggestions as described in the system instructions."
    )


def _advisor_manual_query(req: AdvisorRequest) -> Tuple[str, List[str]]:
    """
    Build a tag-biased manual_search query for the current anomaly.

    The query includes anomaly_type and a compact set of top contributing features.
    """
    per = req.per_feature or {}
    top_items = sorted(per.items(), key=lambda kv: abs(float(kv[1])), reverse=True)[:6]
    top_keys = [str(k) for k, _ in top_items]
    q = f"{req.anomaly_type} " + " ".join(top_keys)
    tags = [req.anomaly_type]
    return q.strip(), tags


async def _advisor_prefetch_context(req: AdvisorRequest) -> Tuple[str, str]:
    """
    Prefetch manual and anomaly explanation context to bias the advisor output.

    This function calls manual_search and explain_anomaly (when available) and
    returns compact context snippets for the prompt.
    """
    manual_text = ""
    explain_text = ""

    try:
        if "manual_search" in TOOLS:
            query, tags = _advisor_manual_query(req)
            # manual_search schema requires 'scenario_tag' (string) and 'max_results' (int)
            args = {"query": query, "max_results": 6}
            if tags:
                args["scenario_tag"] = tags[0]

            out = await _call_tool_internal("manual_search", args)
            manual_text = _tool_output_to_context_text("manual_search", out)
    except Exception as e:
        log.warning("advisor.prefetch.manual_search_failed error=%s", str(e))

    try:
        if "explain_anomaly" in TOOLS:
            # Calculate severity using the centralized function
            severity_int = calculate_anomaly_severity(req.score, req.threshold)
            
            overrides: Dict[str, Any] = {
                "equipment_id": req.equipment_id,
                # anomaly_type removed: not in explain_anomaly schema
                "score": req.score,
                "threshold": req.threshold,
                "per_feature": req.per_feature or {},
                "recent": req.recent or {},
                "severity": severity_int,  # Pass calculated severity
            }
            out = await _call_tool_internal("explain_anomaly", overrides)
            explain_text = _tool_output_to_context_text("explain_anomaly", out)
    except Exception as e:
        log.warning("advisor.prefetch.explain_anomaly_failed error=%s", str(e))

    return manual_text, explain_text


async def _advisor_suggest_one(req_model: AdvisorRequest) -> Dict[str, Any]:
    """
    Run the advisor profile once and return the structured suggestion object.

    The result is a dict with equipment_id, anomaly_type, severity, analysis, and
    a non-empty suggestions list.
    """
    llm = await _ag_llm_ensure()
    sys_text = _advisor_system_text()
    manual_ctx, explain_ctx = await _advisor_prefetch_context(req_model)
    usr_text = _make_advisor_user_text(req_model, manual_ctx, explain_ctx)
    schema = _advisor_response_schema()

    log.info(
        "advisor.request equipment_id=%s anomaly_type=%s score=%.6f threshold=%.6f",
        req_model.equipment_id,
        req_model.anomaly_type,
        req_model.score,
        req_model.threshold,
    )

    async with llm_slot(kind="advisor", queue_is_inf=True):
        raw = await asyncio.to_thread(_ask_model_sync_json, llm, sys_text, usr_text, schema)

    content = (raw.get("choices") or [{}])[0].get("message", {}).get("content", "") or ""

    log.info("DEBUG: Raw LLM output length: %d chars", len(content))
    if len(content) > 0:
        log.info("DEBUG: Last 100 chars: ...%s", content[-100:])

    log.info("advisor.response.raw content=%s", content)

    obj: Optional[Dict[str, Any]] = None
    try:
        obj = json.loads(content)
    except Exception:
        obj = _extract_json(content)

    if not isinstance(obj, dict):
        raise ValueError("advisor response contains no JSON object")

    obj.setdefault("equipment_id", req_model.equipment_id)
    obj.setdefault("anomaly_type", req_model.anomaly_type)

    suggestions = obj.get("suggestions")
    if not isinstance(suggestions, list) or not suggestions:
        raise ValueError("advisor response did not include a non-empty 'suggestions' array")

    return obj


"""
═══════════════════════════════════════════════════════════════════════════════
AGENT - ENDPOINTS
═══════════════════════════════════════════════════════════════════════════════
"""


@app.post("/agent/solve")
async def agent_solve(body: AgentRequest):
    """
    Non-streaming agent endpoint that returns a single result.

    The endpoint either returns a direct LLM answer or executes one tool call
    and formats the result into a human-readable explanation for the UI.
    """
    t0 = time.perf_counter()
    code_label = "200"

    log.info(
        "agent.solve.request endpoint=/agent/solve prompt_length=%d prompt=%s",
        len(body.prompt) if body.prompt else 0,
        body.prompt,
    )

    if not body.prompt or not body.prompt.strip():
        code_label = "400"
        log.warning("agent.solve.rejected reason=empty_prompt")
        return JSONResponse(
            {
                "ok": False,
                "error": "Prompt cannot be empty. Please enter a question or request.",
            },
            status_code=400,
        )

    try:
        step = await _agent_one_step(body.prompt)

        if "direct_text" in step:
            text = step["direct_text"]
            response = {
                "ok": True,
                "type": "answer",
                "text": text,
                "result": step["result"],
            }
            log.info(
                "agent.solve.response type=answer text=%s",
                text,
            )
            return JSONResponse(response)
        else:
            tool_name = step["proposal"].get("tool", "unknown")
            tool_args = step["proposal"].get("arguments", {})
            result = step["result"]

            text = _format_tool_result_as_text(tool_name, result, tool_args)

            response = {
                "ok": True,
                "type": "tool",
                "tool": tool_name,
                "text": text,
                "proposal": step["proposal"],
                "result": result,
            }
            log.info(
                "agent.solve.response type=tool tool=%s text=%s",
                tool_name,
                text,
            )
            return JSONResponse(response)
    except LlmBusyError as e:
        code_label = "200"
        msg = (
            "The AI is currently busy handling another request "
            "and cannot answer right now. Please try again shortly."
        )
        log.warning("agent.solve.busy kind=%s position=%d", e.kind, e.queue_pos)
        return JSONResponse(
            {
                "ok": False,
                "error": msg,
                "reason": "LLM_BUSY",
                "queue_position": e.queue_pos,
            },
            status_code=200,
        )
    except Exception as e:
        code_label = "400"
        log.error(
            "agent.solve.error message=%s",
            str(e),
            exc_info=True,
        )
        return JSONResponse(
            {"ok": False, "error": str(e), "model_output": ""},
            status_code=400,
        )
    finally:
        LATENCY.labels("/agent/solve", "POST").observe(time.perf_counter() - t0)
        REQ_COUNTER.labels("/agent/solve", "POST", code_label).inc()


@app.post("/agent/solve/stream")
async def agent_solve_stream(req: Request):
    """
    Streaming SSE agent endpoint.

    Emits proposal, tool, result-size, result, and done events for each step.

    Unlike the single-step endpoint, this streaming endpoint maintains a short
    message history and feeds compact tool results back into the model so it can
    decide the next tool call or finalize an answer.
    """
    body = await req.json()
    prompt = str(body.get("prompt") or "")
    max_steps = int(body.get("max_steps") or AG_MAX_STEPS)

    log.info(
        "agent.stream.request endpoint=/agent/solve/stream prompt=%s max_steps=%d",
        prompt,
        max_steps,
    )

    async def _gen():
        llm = await _ag_llm_ensure()
        schema = _agent_response_schema()

        sys_text = _agent_system_text()
        usr_text = _make_agent_user_text(prompt)

        messages: List[Dict[str, str]] = [
            {"role": "system", "content": sys_text},
            {"role": "user", "content": usr_text},
        ]

        steps = max(1, max_steps)

        for i in range(steps):
            use_inf_queue = (i > 0)
            try:
                async with llm_slot(kind="agent", queue_is_inf=use_inf_queue):
                    raw = await asyncio.to_thread(
                        _ask_model_sync_json_messages, llm, messages, schema
                    )

                content = (raw.get("choices") or [{}])[0].get("message", {}).get("content", "") or ""
                if AGENT_LOGGING_ENABLED or AG_LOG_RAW:
                    log.info("agent.stream.response.raw content=%s", content)

                obj: Optional[Dict[str, Any]] = None
                try:
                    obj = json.loads(content)
                except Exception:
                    obj = _extract_json(content)

                if not isinstance(obj, dict) or "type" not in obj:
                    raise ValueError("no valid JSON response found")

                response_type = obj.get("type")

                if response_type == "answer":
                    text = str(obj.get("text", "") or "").strip()
                    if not text:
                        raise ValueError("answer type requires non-empty text field")

                    proposal = {"type": "answer"}
                    result = {"content": [{"type": "text", "text": text}], "isError": False}
                    size = _infer_size(result)

                    yield f"event: proposal\ndata: {json.dumps(jsonable_encoder(proposal))}\n\n"
                    yield f"event: tool\ndata: {json.dumps(jsonable_encoder(proposal))}\n\n"
                    yield f"event: result-size\ndata: {json.dumps({'ok': True, 'size': size})}\n\n"
                    yield f"event: result\ndata: {json.dumps(jsonable_encoder(result))}\n\n"

                    log.info("agent.stream.answer text=%s", text)
                    break

                if response_type != "tool":
                    raise ValueError(f"Unknown response type: {response_type}")

                tool_name = str(obj.get("tool") or "")
                args = obj.get("arguments") or {}
                if not tool_name:
                    raise ValueError("tool type requires tool name")
                if tool_name not in TOOLS:
                    raise ValueError(f"Unknown tool: {tool_name}")

                validate_args(TOOLS[tool_name], args)

                proposal = {"type": "tool", "tool": tool_name, "arguments": args}
                yield f"event: proposal\ndata: {json.dumps(jsonable_encoder(proposal))}\n\n"
                yield f"event: tool\ndata: {json.dumps(jsonable_encoder(proposal))}\n\n"

                redacted = _redact_args(args)
                _trace_append(
                    {
                        "ts": time.time(),
                        "tool": tool_name,
                        "phase": "start",
                        "args": redacted,
                        "via": "agent.stream",
                    }
                )

                start = time.perf_counter()
                out = await TOOLS[tool_name].handler(args)
                dur = time.perf_counter() - start
                ok = not out.get("isError", False)

                TOOL_CALLS.labels(tool_name, "ok" if ok else "error").inc()
                TOOL_LATENCY.labels(tool_name).observe(dur)

                _trace_append(
                    {
                        "ts": time.time(),
                        "tool": tool_name,
                        "phase": "end",
                        "ok": ok,
                        "duration_ms": round(dur * 1000, 2),
                        "via": "agent.stream",
                    }
                )

                safe = jsonable_encoder(out)
                size = _infer_size(safe)

                yield f"event: result-size\ndata: {json.dumps({'ok': True, 'size': size})}\n\n"
                yield f"event: result\ndata: {json.dumps(jsonable_encoder(safe))}\n\n"

                messages.append({"role": "assistant", "content": json.dumps(obj, separators=(",", ":"))})

                compact = _compact_tool_feedback_for_agent(tool_name, args, safe)
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "Tool result received:\n"
                            f"{compact}\n\n"
                            "If the result was empty or irrelevant, do NOT retry the same arguments. Try a different query or stop.\n"
                            "If more data is needed, call ONE next tool. Otherwise return an answer.\n"
                            "Return ONLY JSON with the required schema. Do not use emojis."
                        ),
                    }
                )

            except LlmBusyError as e:
                log.warning("agent.stream.busy kind=%s position=%d", e.kind, e.queue_pos)
                payload = {
                    "ok": False,
                    "reason": "LLM_BUSY",
                    "queue_position": e.queue_pos,
                    "message": (
                        "The AI is currently busy (e.g. analyzing an anomaly). "
                        "Please try again shortly."
                    ),
                }
                yield f"event: error\ndata: {json.dumps(payload)}\n\n"
                break
            except Exception as e:
                log.error("agent.stream.error message=%s", str(e), exc_info=True)
                yield f"event: error\ndata: {json.dumps({'message': str(e)})}\n\n"
                break

        yield f"event: done\ndata: {json.dumps({'ok': True})}\n\n"
        log.info("agent.stream.done")

    headers = {
        "Cache-Control": "no-cache, no-transform",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
        "Content-Type": "text/event-stream",
    }
    return StreamingResponse(_gen(), headers=headers)



"""
═══════════════════════════════════════════════════════════════════════════════
ADVISOR - ENDPOINTS
═══════════════════════════════════════════════════════════════════════════════
"""


@app.post("/advisor/suggest")
async def advisor_suggest(body: AdvisorRequest):
    """
    Advisor endpoint returning structured adjustment suggestions.

    This endpoint shares the same local model as /agent/solve but uses a
    narrower system profile and schema-constrained JSON output tailored
    for anomaly handling and automation.
    """
    t0 = time.perf_counter()
    code_label = "200"

    log.info(
        "advisor.suggest.request endpoint=/advisor/suggest equipment_id=%s anomaly_type=%s",
        body.equipment_id,
        body.anomaly_type,
    )

    try:
        result_obj = await _advisor_suggest_one(body)
        suggestions = result_obj.get("suggestions") or []
        count = len(suggestions) if isinstance(suggestions, list) else 0
        log.info(
            "advisor.suggest.response equipment_id=%s anomaly_type=%s suggestions=%d",
            body.equipment_id,
            body.anomaly_type,
            count,
        )
        return JSONResponse(result_obj)
    except LlmBusyError as e:
        code_label = "503"
        log.warning(
            "advisor.suggest.busy equipment_id=%s anomaly_type=%s position=%d",
            body.equipment_id, body.anomaly_type, e.queue_pos,
        )
        return JSONResponse(
            {
                "ok": False,
                "error": "LLM is temporarily busy; advisor could not compute suggestions.",
                "reason": "LLM_BUSY",
                "queue_position": e.queue_pos,
            },
            status_code=503,
        )
    except Exception as e:
        code_label = "400"
        log.error(
            "advisor.suggest.error message=%s",
            str(e),
            exc_info=True,
        )
        return JSONResponse({"ok": False, "error": str(e)}, status_code=400)
    finally:
        LATENCY.labels("/advisor/suggest", "POST").observe(time.perf_counter() - t0)
        REQ_COUNTER.labels("/advisor/suggest", "POST", code_label).inc()
