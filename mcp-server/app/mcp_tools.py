# mcp-server/app/mcp_tools.py
from __future__ import annotations

import os
import re
import json
import math
import asyncio
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, Callable, Awaitable, Optional, List

from jsonschema import validate, ValidationError

# -----------------------------------------------------------------------------
# LLM settings (local, in-process via llama-cpp-python)
# -----------------------------------------------------------------------------
LLAMA_MODEL = os.getenv("MODEL", "/models/Qwen3-8B-Q4_K_M.gguf")
LLM_TEMP = float(os.getenv("LLM_TEMP", "0.2"))
LLM_TOP_P = float(os.getenv("LLM_TOP_P", "0.95"))
LLM_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "256"))
LLM_N_CTX = int(os.getenv("LLAMACPP_N_CTX", "16384"))
LLM_N_GPU_LAYERS = int(os.getenv("LLAMACPP_N_GPU_LAYERS", "0"))
LLM_N_THREADS = int(os.getenv("LLAMACPP_N_THREADS", str(os.cpu_count() or 4)))
LLAMA_CHAT_FORMAT = os.getenv("LLAMA_CHAT_FORMAT", "").strip()  # e.g., "qwen2" if desired

# -----------------------------------------------------------------------------
# Tool registry
# -----------------------------------------------------------------------------
@dataclass
class ToolSpec:
    name: str
    title: str
    description: str
    input_schema: Dict[str, Any]
    output_schema: Dict[str, Any]
    handler: Callable[[Dict[str, Any]], Awaitable[Dict[str, Any]]]

    def as_mcp_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "inputSchema": self.input_schema,
            "outputSchema": self.output_schema,
        }

def validate_args(tool: ToolSpec, args: Dict[str, Any]) -> None:
    validate(instance=args, schema=tool.input_schema)

TOOLS: Dict[str, ToolSpec] = {}

# -----------------------------------------------------------------------------
# Data source switch (file/sql)
# -----------------------------------------------------------------------------
DATA_SOURCE = os.getenv("DATA_SOURCE", "sql").strip().lower()
MOCK_FILE = os.getenv("MOCK_FILE", "/app/mock/mock_data.json")

_file_loaded = False
_file_sensors: List[Dict[str, Any]] = []
_file_readings: List[Dict[str, Any]] = []

def _load_file_data() -> None:
    global _file_loaded, _file_sensors, _file_readings
    if _file_loaded:
        return
    with open(MOCK_FILE, "r", encoding="utf-8") as f:
        blob = json.load(f)
    _file_sensors = blob.get("sensors", [])
    _file_readings = []
    for r in blob.get("readings", []):
        d = r.get("date")
        if isinstance(d, str):
            d = d.replace("T", " ")
        _file_readings.append(
            {
                "id": r.get("id"),
                "sensor_id": r.get("sensor_id"),
                "date": d,
                "value": float(r.get("value")),
            }
        )
    _file_loaded = True

def _parse_dt(dt_str: Optional[str]) -> Optional[datetime]:
    if not dt_str:
        return None
    s = dt_str.replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S%z", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    return None

# -----------------------------------------------------------------------------
# File-mode handlers
# -----------------------------------------------------------------------------
async def _file_list_sensors(_: Dict[str, Any]) -> Dict[str, Any]:
    _load_file_data()
    return {
        "content": [{"type": "text", "text": f"Found {len(_file_sensors)} sensors."}],
        "structuredContent": {"sensors": _file_sensors},
    }

async def _file_get_sensor(args: Dict[str, Any]) -> Dict[str, Any]:
    _load_file_data()
    sid = int(args["sensor_id"])
    s = next((x for x in _file_sensors if int(x.get("id")) == sid), None)
    if not s:
        return {"content": [{"type": "text", "text": f"Sensor {sid} not found"}], "isError": True}
    return {
        "content": [{"type": "text", "text": f"Sensor[{sid}] {s.get('name')}"}],
        "structuredContent": {"sensor": s},
    }

async def _file_get_sensor_readings(args: Dict[str, Any]) -> Dict[str, Any]:
    _load_file_data()
    sid = int(args["sensor_id"])
    start = _parse_dt(args.get("start"))
    end = _parse_dt(args.get("end"))
    rows = [r for r in _file_readings if int(r["sensor_id"]) == sid]
    if start:
        rows = [r for r in rows if (_parse_dt(r["date"]) or datetime.min) >= start]
    if end:
        rows = [r for r in rows if (_parse_dt(r["date"]) or datetime.max) <= end]
    return {
        "content": [{"type": "text", "text": f"{len(rows)} readings for sensor {sid}"}],
        "structuredContent": {"readings": rows},
    }

# -----------------------------------------------------------------------------
# SQL-mode handlers (lazy import to avoid import-time side effects)
# -----------------------------------------------------------------------------
def _sql_imports():
    from database.database_manager import (
        get_all_sensors,
        get_sensor,
        get_sensor_readings,
        get_database_schema_tables,
        llm_select_query,
    )
    return get_all_sensors, get_sensor, get_sensor_readings, get_database_schema_tables, llm_select_query

async def _sql_list_sensors(_: Dict[str, Any]) -> Dict[str, Any]:
    get_all_sensors, _, _, _, _ = _sql_imports()
    sensors = get_all_sensors()
    return {
        "content": [{"type": "text", "text": f"Found {len(sensors)} sensors."}],
        "structuredContent": {"sensors": sensors},
    }

async def _sql_get_sensor(args: Dict[str, Any]) -> Dict[str, Any]:
    _, get_sensor, _, _, _ = _sql_imports()
    s = get_sensor(int(args["sensor_id"]))
    return {
        "content": [{"type": "text", "text": f"Sensor[{s.get('id')}] {s.get('name')}"}],
        "structuredContent": {"sensor": s},
    }

async def _sql_get_sensor_readings(args: Dict[str, Any]) -> Dict[str, Any]:
    _, _, get_sensor_readings, _, _ = _sql_imports()
    sid = int(args["sensor_id"])
    start = args.get("start") or ""
    end = args.get("end") or ""
    rows = get_sensor_readings(sid, start, end) or []
    return {
        "content": [{"type": "text", "text": f"{len(rows)} readings for sensor {sid}"}],
        "structuredContent": {"readings": rows},
    }

async def _sql_get_database_schema_tables(_: Dict[str, Any]) -> Dict[str, Any]:
    _, _, _, get_database_schema_tables, _ = _sql_imports()
    schema = get_database_schema_tables() or []
    return {
        "content": [{"type": "text", "text": f"Retrieved schema for {len(schema)} table columns"}],
        "structuredContent": {"table_columns": schema},
    }

async def _sql_select_query(args: Dict[str, Any]) -> Dict[str, Any]:
    _, _, _, _, llm_select_query = _sql_imports()
    query = args.get("query") or ""
    query_result = llm_select_query(query)
    return {
        "content": [{"type": "text", "text": f"Query executed successfully, returned {len(query_result)} rows"}],
        "structuredContent": {"query_result": query_result},
    }

# -----------------------------------------------------------------------------
# Llama local (in-process) — lazy loader + chat wrapper
# -----------------------------------------------------------------------------
_LLM = None
_LLM_LOCK = asyncio.Lock()

async def _ensure_llm():
    """
    Lazily load the GGUF model via llama-cpp-python in a worker thread so we
    don't block the event loop. Uses environment variables for config.
    """
    global _LLM
    if _LLM is not None:
        return _LLM

    async with _LLM_LOCK:
        if _LLM is not None:
            return _LLM

        def _load():
            # Import here to avoid module import if users never call the tool
            from llama_cpp import Llama
            kwargs: Dict[str, Any] = {
                "model_path": LLAMA_MODEL,
                "n_ctx": LLM_N_CTX,
                "n_threads": LLM_N_THREADS,
                "n_gpu_layers": LLM_N_GPU_LAYERS,
                "verbose": False,
                # tip: pass "chat_format" only if provided; some models (Qwen) benefit from "qwen2"
            }
            if LLAMA_CHAT_FORMAT:
                kwargs["chat_format"] = LLAMA_CHAT_FORMAT
            return Llama(**kwargs)

        _LLM = await asyncio.to_thread(_load)
        return _LLM

async def _llama_chat_local(messages: List[Dict[str, str]]) -> str:
    """
    Run a small chat completion against the local model and return text.
    """
    llm = await _ensure_llm()

    def _run():
        # llama-cpp-python public API: create_chat_completion(messages=[...], ...)
        # returns an OpenAI-like dict; we take choices[0].message.content
        return llm.create_chat_completion(
            messages=messages,
            temperature=LLM_TEMP,
            top_p=LLM_TOP_P,
            max_tokens=LLM_MAX_TOKENS,
        )

    out = await asyncio.to_thread(_run)
    try:
        return (out.get("choices") or [{}])[0].get("message", {}).get("content", "").strip()
    except Exception:
        return json.dumps(out, separators=(",", ":"))[:1000]

_JSON_RE = re.compile(r"\{.*\}", re.S)

def _try_json(s: str) -> Optional[Dict[str, Any]]:
    m = _JSON_RE.search(s or "")
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None

# -----------------------------------------------------------------------------
# explain_anomaly (uses local LLM for natural-language text; structure computed deterministically)
# -----------------------------------------------------------------------------
def _severity_from_ratio(r: float) -> str:
    if r >= 1.25:
        return "high"
    if r >= 0.90:
        return "medium"
    return "low"

def _top_k(per_feature: Dict[str, float], k: int = 3) -> List[Dict[str, Any]]:
    items = sorted(per_feature.items(), key=lambda kv: kv[1], reverse=True)
    return [{"name": n, "contribution": float(v)} for n, v in items[:k]]

def _suggest_causes_actions(top_names: List[str]) -> tuple[List[str], List[str]]:
    causes: List[str] = []
    actions: List[str] = []
    name_set = {n.lower() for n in top_names}

    def add_many(dst: List[str], vals: List[str]):
        for v in vals:
            if v not in dst:
                dst.append(v)

    if any("temp" in n for n in name_set):
        add_many(causes, ["abnormal temperature", "cooling flow restriction", "sensor drift or seating"])
        add_many(actions, ["verify cooling paths and setpoints", "inspect temperature sensor seating", "check filters/fouling"])
    if any("vib" in n for n in name_set):
        add_many(causes, ["increased vibration", "bearing wear or imbalance", "loosened mounts"])
        add_many(actions, ["inspect bearings", "check mounts and alignment", "re-run balance check"])
    if any("current" in n or "amp" in n for n in name_set):
        add_many(causes, ["elevated current draw", "mechanical load increase"])
        add_many(actions, ["compare phase currents", "check for mechanical binding"])

    # Generic fallbacks
    if not causes:
        add_many(causes, ["sensor drift", "process disturbance"])
    if not actions:
        add_many(actions, ["review last maintenance changes", "validate sensor wiring"])

    return causes, actions

async def _explain_anomaly(args: Dict[str, Any]) -> Dict[str, Any]:
    equipment_id: str = args["equipment_id"]
    score: float = float(args["score"])
    threshold: float = float(args["threshold"])
    per_feature: Dict[str, float] = dict(args["per_feature"])
    recent: Dict[str, float] = dict(args.get("recent") or {})

    ratio = (score / threshold) if threshold > 0 else float("inf")
    severity = _severity_from_ratio(ratio)
    top_features = _top_k(per_feature, k=3)
    causes, actions = _suggest_causes_actions([t["name"] for t in top_features])

    # Ask the local LLM for a compact operator-facing paragraph (text only).
    sys = (
        "You are an industrial operations assistant. "
        "Write one short paragraph for an operator about the anomaly. "
        "No markdown, no lists, no newlines. Keep it 1–3 sentences, concrete and pragmatic."
    )
    user = (
        f"equipment_id: {equipment_id}\n"
        f"score: {score:.3f}\n"
        f"threshold: {threshold:.3f}\n"
        f"severity: {severity}\n"
        f"top_features: {json.dumps(top_features, separators=(',',':'))}\n"
        f"recent_values: {json.dumps(recent or {}, separators=(',',':'))}"
    )
    try:
        llm_text = await _llama_chat_local(
            [
                {"role": "system", "content": sys},
                {"role": "user", "content": user},
            ]
        )
        llm_text = llm_text.strip().replace("\n", " ")
        if not llm_text:
            raise RuntimeError("empty llm output")
    except Exception as e:
        # Hard fallback if model is missing or errors out
        top_str = ", ".join(f"{t['name']}({t['contribution']:.3f})" for t in top_features)
        llm_text = (
            f"{equipment_id}: anomaly score {score:.3f} vs threshold {threshold:.3f} ({severity}). "
            f"Top drivers: {top_str}. Recommend: {', '.join(actions[:3])}."
        )

    structured = {
        "explanation": {
            "summary": f"{equipment_id}: anomaly score {score:.3f} vs threshold {threshold:.3f} ({severity}).",
            "severity": severity,
            "top_features": top_features,
            "causes": causes,
            "actions": actions,
        }
    }

    return {
        "content": [{"type": "text", "text": llm_text}],
        "structuredContent": structured,
    }

# -----------------------------------------------------------------------------
# Register tools
# -----------------------------------------------------------------------------
common_tools = [
    (
        "list_sensors",
        "List Sensors",
        "Return all sensors from the database.",
        {"type": "object", "properties": {}, "additionalProperties": False},
        {
            "type": "object",
            "properties": {"sensors": {"type": "array", "items": {"type": "object"}}},
            "required": ["sensors"],
            "additionalProperties": False,
        },
    ),
    (
        "get_sensor",
        "Get Sensor",
        "Return a single sensor record by sensor_id.",
        {
            "type": "object",
            "properties": {"sensor_id": {"type": "integer"}},
            "required": ["sensor_id"],
            "additionalProperties": False,
        },
        {
            "type": "object",
            "properties": {"sensor": {"type": "object"}},
            "required": ["sensor"],
            "additionalProperties": False,
        },
    ),
    (
        "get_sensor_readings",
        "Get Sensor Readings",
        "Return readings for a sensor between optional start and end.",
        {
            "type": "object",
            "properties": {"sensor_id": {"type": "integer"}, "start": {"type": "string"}, "end": {"type": "string"}},
            "required": ["sensor_id"],
            "additionalProperties": False,
        },
        {
            "type": "object",
            "properties": {"readings": {"type": "array", "items": {"type": "object"}}},
            "required": ["readings"],
            "additionalProperties": False,
        },
    ),
]

if DATA_SOURCE == "file":
    handlers = {
        "list_sensors": _file_list_sensors,
        "get_sensor": _file_get_sensor,
        "get_sensor_readings": _file_get_sensor_readings,
    }
else:
    handlers = {
        "list_sensors": _sql_list_sensors,
        "get_sensor": _sql_get_sensor,
        "get_sensor_readings": _sql_get_sensor_readings,
        "get_database_schema_tables": _sql_get_database_schema_tables,
        "select_query": _sql_select_query,
    }
    # Also register SQL-only tools’ schemas:
    common_tools.extend(
        [
            (
                "get_database_schema_tables",
                "Get Database Schema Tables",
                "Return database schema including tables and columns for read-only queries.",
                {"type": "object", "properties": {}, "additionalProperties": False},
                {
                    "type": "object",
                    "properties": {"table_columns": {"type": "array", "items": {"type": "object"}}},
                    "required": ["table_columns"],
                    "additionalProperties": False,
                },
            ),
            (
                "select_query",
                "Select Query",
                "Execute a read-only SELECT query and return rows.",
                {
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                    "required": ["query"],
                    "additionalProperties": False,
                },
                {
                    "type": "object",
                    "properties": {"query_result": {"type": "array", "items": {"type": "object"}}},
                    "required": ["query_result"],
                    "additionalProperties": False,
                },
            ),
        ]
    )

# Register shared tools
for name, title, desc, ins, outs in common_tools:
    TOOLS[name] = ToolSpec(
        name=name,
        title=title,
        description=desc,
        input_schema=ins,
        output_schema=outs,
        handler=handlers[name],
    )

# Register explain_anomaly (local LLM)
TOOLS["explain_anomaly"] = ToolSpec(
    name="explain_anomaly",
    title="Explain Anomaly",
    description="Generate a concise operator-facing explanation with likely causes and next actions.",
    input_schema={
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "equipment_id": {"type": "string"},
            "score": {"type": "number"},
            "threshold": {"type": "number"},
            "per_feature": {"type": "object", "additionalProperties": {"type": "number"}},
            "recent": {"type": "object", "additionalProperties": {"type": "number"}},
        },
        "required": ["equipment_id", "score", "threshold", "per_feature"],
    },
    output_schema={
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "explanation": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "summary": {"type": "string"},
                    "severity": {"type": "string"},
                    "top_features": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {"name": {"type": "string"}, "contribution": {"type": "number"}},
                            "required": ["name", "contribution"],
                        },
                    },
                    "causes": {"type": "array", "items": {"type": "string"}},
                    "actions": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["summary", "severity", "top_features", "causes", "actions"],
            }
        },
        "required": ["explanation"],
    },
    handler=_explain_anomaly,
)
