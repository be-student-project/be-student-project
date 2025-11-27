from __future__ import annotations

import re
import json
import os
import asyncio
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, Callable, Awaitable, Optional, List

from jsonschema import validate, ValidationError

from config.load_perf import load_performance_profile
from config import data_source as get_data_source_config

"""
═══════════════════════════════════════════════════════════════════════════════
CONFIGURATION & PERFORMANCE PROFILE
═══════════════════════════════════════════════════════════════════════════════
"""

_PERF_PROFILE = None


def _get_profile():
    """
    Lazily load the performance profile and cache it globally.

    Returns the PerformanceProfile instance containing model path, context
    window, threading configuration, GPU layers, and decoding parameters.
    """
    global _PERF_PROFILE
    if _PERF_PROFILE is None:
        _PERF_PROFILE = load_performance_profile()
    return _PERF_PROFILE


"""
═══════════════════════════════════════════════════════════════════════════════
TOOL REGISTRY
═══════════════════════════════════════════════════════════════════════════════
"""


@dataclass
class ToolSpec:
    """
    Specification for an MCP tool.

    Describes the tool's identity, input and output schemas, and the async
    handler that implements the tool behavior.
    """

    name: str
    title: str
    description: str
    input_schema: Dict[str, Any]
    output_schema: Dict[str, Any]
    handler: Callable[[Dict[str, Any]], Awaitable[Dict[str, Any]]]

    def as_mcp_dict(self) -> Dict[str, Any]:
        """
        Convert ToolSpec to MCP protocol dictionary representation.

        The returned dictionary matches the MCP tools/list format so it can be
        exposed directly to MCP clients and agents.
        """
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "inputSchema": self.input_schema,
            "outputSchema": self.output_schema,
        }


def validate_args(tool: ToolSpec, args: Dict[str, Any]) -> None:
    """
    Validate tool arguments against the tool's input JSON Schema.

    Raises jsonschema.ValidationError when the provided arguments do not
    conform to the schema attached to the tool specification.
    """
    validate(instance=args, schema=tool.input_schema)


TOOLS: Dict[str, ToolSpec] = {}

"""
═══════════════════════════════════════════════════════════════════════════════
DATA SOURCE CONFIGURATION (FILE/SQL)
═══════════════════════════════════════════════════════════════════════════════
"""

_ds_config = get_data_source_config()
DATA_SOURCE = _ds_config["data_source"]
MOCK_FILE = _ds_config["mock_file"]

_file_loaded = False
_file_sensors: List[Dict[str, Any]] = []
_file_readings: List[Dict[str, Any]] = []


def _load_file_data() -> None:
    """
    Load sensor and reading data from the mock JSON file.

    Data is cached in module-level variables to avoid repeated disk I/O and
    to normalize timestamp formats for downstream processing.
    """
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
    """
    Parse a datetime string using multiple formats.

    Handles both timezone-aware and naive formats and returns None when
    parsing is unsuccessful.
    """
    if not dt_str:
        return None
    s = dt_str.replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S%z", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    return None


"""
═══════════════════════════════════════════════════════════════════════════════
FILE-MODE HANDLERS
═══════════════════════════════════════════════════════════════════════════════
"""


async def _file_list_sensors(_: Dict[str, Any]) -> Dict[str, Any]:
    """
    File-mode handler that returns all sensors from the mock JSON dataset.
    """
    _load_file_data()
    return {
        "content": [{"type": "text", "text": f"Found {len(_file_sensors)} sensors."}],
        "structuredContent": {"sensors": _file_sensors},
    }


async def _file_get_sensor(args: Dict[str, Any]) -> Dict[str, Any]:
    """
    File-mode handler that returns a single sensor by ID from the mock dataset.
    """
    _load_file_data()
    sid = int(args["sensor_id"])
    s = next((x for x in _file_sensors if int(x.get("id")) == sid), None)
    if not s:
        return {
            "content": [{"type": "text", "text": f"Sensor {sid} not found"}],
            "isError": True,
        }
    return {
        "content": [{"type": "text", "text": f"Sensor[{sid}] {s.get('name')}"}],
        "structuredContent": {"sensor": s},
    }


async def _file_get_sensor_readings(args: Dict[str, Any]) -> Dict[str, Any]:
    """
    File-mode handler that returns readings for a sensor.

    Optional start and end timestamps can be provided to restrict the returned
    readings to a given time window.
    """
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


"""
═══════════════════════════════════════════════════════════════════════════════
SQL-MODE HANDLERS
═══════════════════════════════════════════════════════════════════════════════
"""


def _sql_imports():
    """
    Lazily import database access helpers to avoid import-time side effects.

    Returns a tuple of callables:
    (get_all_sensors, get_sensor, get_sensor_readings,
     get_database_schema_tables, llm_select_query)
    """
    from database.database_manager import (
        get_all_sensors,
        get_sensor,
        get_sensor_readings,
        get_database_schema_tables,
        llm_select_query,
    )

    return (
        get_all_sensors,
        get_sensor,
        get_sensor_readings,
        get_database_schema_tables,
        llm_select_query,
    )


async def _sql_list_sensors(_: Dict[str, Any]) -> Dict[str, Any]:
    """
    SQL-mode handler that returns all sensors from the database.
    """
    get_all_sensors, _, _, _, _ = _sql_imports()
    sensors = get_all_sensors()
    return {
        "content": [{"type": "text", "text": f"Found {len(sensors)} sensors."}],
        "structuredContent": {"sensors": sensors},
    }


async def _sql_get_sensor(args: Dict[str, Any]) -> Dict[str, Any]:
    """
    SQL-mode handler that returns a single sensor by ID from the database.
    """
    _, get_sensor, _, _, _ = _sql_imports()
    s = get_sensor(int(args["sensor_id"]))
    return {
        "content": [{"type": "text", "text": f"Sensor[{s.get('id')}] {s.get('name')}"}],
        "structuredContent": {"sensor": s},
    }


async def _sql_get_sensor_readings(args: Dict[str, Any]) -> Dict[str, Any]:
    """
    SQL-mode handler that returns readings for a sensor.

    Optional start and end timestamp strings can be provided to limit the
    returned rows to a particular time interval.
    """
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
    """
    SQL-mode handler that returns database schema tables and columns.
    """
    _, _, _, get_database_schema_tables, _ = _sql_imports()
    schema = get_database_schema_tables() or []
    return {
        "content": [
            {
                "type": "text",
                "text": f"Retrieved schema for {len(schema)} table columns",
            }
        ],
        "structuredContent": {"table_columns": schema},
    }


async def _sql_select_query(args: Dict[str, Any]) -> Dict[str, Any]:
    """
    SQL-mode handler that executes a read-only SELECT query.

    Returns the result rows as structuredContent and a short text summary.
    """
    _, _, _, _, llm_select_query = _sql_imports()
    query = args.get("query") or ""
    query_result = llm_select_query(query)
    return {
        "content": [
            {
                "type": "text",
                "text": f"Query executed successfully, returned {len(query_result)} rows",
            }
        ],
        "structuredContent": {"query_result": query_result},
    }


"""
═══════════════════════════════════════════════════════════════════════════════
LOCAL LLM (LLAMA.CPP IN-PROCESS)
═══════════════════════════════════════════════════════════════════════════════
"""

_LLM = None
_LLM_LOCK = asyncio.Lock()

_verbose_env = os.getenv("LLAMA_VERBOSE", "0")
verbose = _verbose_env == "1"


async def _ensure_llm():
    """
    Lazily load the GGUF model via llama-cpp-python.

    Loads the model in a worker thread using the unified performance profile.
    The llama.cpp verbose flag is disabled by default to avoid hardware-level
    logging noise, but can be re-enabled via the LLAMA_VERBOSE environment
    variable when deeper diagnostics are required.
    """
    global _LLM
    if _LLM is not None:
        return _LLM

    async with _LLM_LOCK:
        if _LLM is not None:
            return _LLM

        def _load():
            from llama_cpp import Llama

            profile = _get_profile()
            kwargs: Dict[str, Any] = {
                "model_path": profile.model_path,
                "n_ctx": profile.n_ctx,
                "n_threads": profile.n_threads,
                "n_gpu_layers": profile.n_gpu_layers,
                "n_batch": profile.n_batch,
                "use_mlock": profile.use_mlock,
                "use_mmap": profile.use_mmap,
                "verbose": verbose,
            }
            if profile.chat_format:
                kwargs["chat_format"] = profile.chat_format
            return Llama(**kwargs)

        _LLM = await asyncio.to_thread(_load)
        return _LLM


async def _llama_chat_local(messages: List[Dict[str, str]]) -> str:
    """
    Run a chat completion against the local model and return text.

    Executes the llama.cpp call in a worker thread to keep the asyncio event
    loop responsive. Returns either the message content or, on error, a
    truncated JSON dump of the raw response.
    """
    llm = await _ensure_llm()
    profile = _get_profile()

    def _run():
        return llm.create_chat_completion(
            messages=messages,
            temperature=profile.temp,
            top_p=profile.top_p,
            max_tokens=profile.max_tokens,
        )

    out = await asyncio.to_thread(_run)
    try:
        return (
            (out.get("choices") or [{}])[0]
            .get("message", {})
            .get("content", "")
            .strip()
        )
    except Exception:
        return json.dumps(out, separators=(",", ":"))[:1000]


_JSON_RE = re.compile(r"\{.*\}", re.S)


def _try_json(s: str) -> Optional[Dict[str, Any]]:
    """
    Extract and parse the first JSON object from a string.

    Returns None when no valid JSON object can be found in the input.
    """
    m = _JSON_RE.search(s or "")
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


"""
═══════════════════════════════════════════════════════════════════════════════
ANOMALY EXPLANATION - HELPER FUNCTIONS
═══════════════════════════════════════════════════════════════════════════════
"""


def _severity_from_ratio(r: float) -> str:
    """
    Determine anomaly severity from score-to-threshold ratio.

    Returns one of 'high', 'medium', or 'low' based on configured thresholds.
    """
    if r >= 1.25:
        return "high"
    if r >= 0.90:
        return "medium"
    return "low"


def _top_k(per_feature: Dict[str, float], k: int = 3) -> List[Dict[str, Any]]:
    """
    Return the top k features by contribution in descending order.
    """
    items = sorted(per_feature.items(), key=lambda kv: kv[1], reverse=True)
    return [{"name": n, "contribution": float(v)} for n, v in items[:k]]


def _suggest_causes_actions(top_names: List[str]) -> tuple[List[str], List[str]]:
    """
    Suggest likely causes and actions based on feature names.

    Uses simple heuristics keyed on feature name patterns such as temperature,
    vibration, or current to derive plausible causes and recommended actions.
    """
    causes: List[str] = []
    actions: List[str] = []
    name_set = {n.lower() for n in top_names}

    def add_many(dst: List[str], vals: List[str]):
        for v in vals:
            if v not in dst:
                dst.append(v)

    if any("temp" in n for n in name_set):
        add_many(
            causes,
            ["abnormal temperature", "cooling flow restriction", "sensor drift or seating"],
        )
        add_many(
            actions,
            [
                "verify cooling paths and setpoints",
                "inspect temperature sensor seating",
                "check filters/fouling",
            ],
        )
    if any("vib" in n for n in name_set):
        add_many(
            causes,
            ["increased vibration", "bearing wear or imbalance", "loosened mounts"],
        )
        add_many(
            actions,
            ["inspect bearings", "check mounts and alignment", "re-run balance check"],
        )
    if any("current" in n or "amp" in n for n in name_set):
        add_many(
            causes,
            ["elevated current draw", "mechanical load increase"],
        )
        add_many(
            actions,
            ["compare phase currents", "check for mechanical binding"],
        )

    if not causes:
        add_many(causes, ["sensor drift", "process disturbance"])
    if not actions:
        add_many(actions, ["review last maintenance changes", "validate sensor wiring"])

    return causes, actions


"""
═══════════════════════════════════════════════════════════════════════════════
ANOMALY EXPLANATION - MAIN HANDLER
═══════════════════════════════════════════════════════════════════════════════
"""


async def _explain_anomaly(args: Dict[str, Any]) -> Dict[str, Any]:
    """
    Generate a natural-language explanation of an anomaly.

    Uses the local LLM to create an operator-facing summary, together with
    deterministic severity, contributing features, and suggested actions.
    """
    equipment_id: str = args["equipment_id"]
    score: float = float(args["score"])
    threshold: float = float(args["threshold"])
    per_feature: Dict[str, float] = dict(args["per_feature"])
    recent: Dict[str, float] = dict(args.get("recent") or {})

    ratio = (score / threshold) if threshold > 0 else float("inf")
    severity = _severity_from_ratio(ratio)
    top_features = _top_k(per_feature, k=3)
    causes, actions = _suggest_causes_actions([t["name"] for t in top_features])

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
    except Exception:
        top_str = ", ".join(
            f"{t['name']}({t['contribution']:.3f})" for t in top_features
        )
        llm_text = (
            f"{equipment_id}: anomaly score {score:.3f} vs threshold "
            f"{threshold:.3f} ({severity}). "
            f"Top drivers: {top_str}. "
            f"Recommend: {', '.join(actions[:3])}."
        )

    structured = {
        "explanation": {
            "summary": (
                f"{equipment_id}: anomaly score {score:.3f} vs "
                f"threshold {threshold:.3f} ({severity})."
            ),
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


"""
═══════════════════════════════════════════════════════════════════════════════
TOOL REGISTRATION
═══════════════════════════════════════════════════════════════════════════════
"""

common_tools = [
    (
        "list_sensors",
        "List Sensors",
        "Return all sensors from the database.",
        {"type": "object", "properties": {}, "additionalProperties": False},
        {
            "type": "object",
            "properties": {
                "sensors": {"type": "array", "items": {"type": "object"}}
            },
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
            "properties": {
                "sensor_id": {"type": "integer"},
                "start": {"type": "string"},
                "end": {"type": "string"},
            },
            "required": ["sensor_id"],
            "additionalProperties": False,
        },
        {
            "type": "object",
            "properties": {
                "readings": {"type": "array", "items": {"type": "object"}}
            },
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
    common_tools.extend(
        [
            (
                "get_database_schema_tables",
                "Get Database Schema Tables",
                "Return database schema including tables and columns for read-only queries.",
                {"type": "object", "properties": {}, "additionalProperties": False},
                {
                    "type": "object",
                    "properties": {
                        "table_columns": {
                            "type": "array",
                            "items": {"type": "object"},
                        }
                    },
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
                    "properties": {
                        "query_result": {
                            "type": "array",
                            "items": {"type": "object"},
                        }
                    },
                    "required": ["query_result"],
                    "additionalProperties": False,
                },
            ),
        ]
    )

for name, title, desc, ins, outs in common_tools:
    TOOLS[name] = ToolSpec(
        name=name,
        title=title,
        description=desc,
        input_schema=ins,
        output_schema=outs,
        handler=handlers[name],
    )

TOOLS["explain_anomaly"] = ToolSpec(
    name="explain_anomaly",
    title="Explain Anomaly",
    description=(
        "Generate a concise operator-facing explanation with likely causes "
        "and next actions."
    ),
    input_schema={
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "equipment_id": {"type": "string"},
            "score": {"type": "number"},
            "threshold": {"type": "number"},
            "per_feature": {
                "type": "object",
                "additionalProperties": {"type": "number"},
            },
            "recent": {
                "type": "object",
                "additionalProperties": {"type": "number"},
            },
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
                            "properties": {
                                "name": {"type": "string"},
                                "contribution": {"type": "number"},
                            },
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
