from __future__ import annotations
import os, json
from dataclasses import dataclass
from typing import Any, Dict, Callable, Awaitable, Optional, List
from jsonschema import validate, ValidationError
from datetime import datetime

# ---------------- Tool registry ----------------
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

# ---------------- Data source switch ----------------
DATA_SOURCE = os.getenv("DATA_SOURCE", "sql").strip().lower()
MOCK_FILE = os.getenv("MOCK_FILE", "/app/mock/mock_data.json")

# File helpers (used when DATA_SOURCE=file)
_file_loaded = False
_file_sensors: List[Dict[str, Any]] = []
_file_readings: List[Dict[str, Any]] = []

def _load_file_data():
    global _file_loaded, _file_sensors, _file_readings
    if _file_loaded:
        return
    with open(MOCK_FILE, "r", encoding="utf-8") as f:
        blob = json.load(f)
    _file_sensors = blob.get("sensors", [])
    # normalize timestamps to ISO (no tz) for consistent filtering
    _file_readings = []
    for r in blob.get("readings", []):
        d = r.get("date")
        # tolerate 'YYYY-mm-ddTHH:MM:SS' or with space
        if isinstance(d, str):
            d = d.replace("T", " ")
        _file_readings.append({
            "id": r.get("id"),
            "sensor_id": r.get("sensor_id"),
            "date": d,
            "value": float(r.get("value")),
        })
    _file_loaded = True

def _parse_dt(dt_str: Optional[str]) -> Optional[datetime]:
    if not dt_str:
        return None
    s = dt_str.replace("T", " ")
    # allow with or without timezone
    for fmt in ("%Y-%m-%d %H:%M:%S%z", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            pass
    return None

# ---------------- Handlers: FILE mode ----------------
async def _file_list_sensors(_: Dict[str, Any]) -> Dict[str, Any]:
    _load_file_data()
    return {
        "content": [{"type": "text", "text": f"Found {_file_sensors and len(_file_sensors) or 0} sensors."}],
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

# ---------------- Handlers: SQL mode (lazy import) ----------------
def _sql_imports():
    from database.database_manager import get_all_sensors, get_sensor, get_sensor_readings, get_database_schema_tables, llm_select_query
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

async def _sql_get_database_schema_tables() -> Dict[str, Any]:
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

# ---------------- Register tools ----------------
common_tools = [
    ("list_sensors", "List Sensors", "Return all sensors defined in the data source.",
     {"type": "object", "properties": {}, "additionalProperties": False},
     {"type": "object", "properties": {"sensors": {"type": "array", "items": {"type": "object"}}}, "required": ["sensors"]}),
    ("get_sensor", "Get Sensor", "Return a single sensor record by sensor_id.",
     {"type": "object", "properties": {"sensor_id": {"type": "integer"}}, "required": ["sensor_id"], "additionalProperties": False},
     {"type": "object", "properties": {"sensor": {"type": "object"}}, "required": ["sensor"]}),
    ("get_sensor_readings", "Get Sensor Readings", "Return readings for sensor_id between optional start and end.",
     {"type": "object", "properties": {
         "sensor_id": {"type": "integer"},
         "start": {"type": "string", "description": "YYYY-mm-dd HH:MM:SS±HH:MM"},
         "end": {"type": "string", "description": "YYYY-mm-dd HH:MM:SS±HH:MM"},
     }, "required": ["sensor_id"], "additionalProperties": False},
     {"type": "object", "properties": {"readings": {"type": "array", "items": {"type": "object"}}}, "required": ["readings"]}),

    ("get_database_schema_tables", "Get Database Schema Tables", "Get the complete database schema including all tables, columns, data types, and constraints; ordered by table and primary key. Use this to understand what data is available before writing queries.",
     {"type": "object", "properties": {}, "additionalProperties": False},
     {"type": "object", "properties": {"table_columns": {"type": "array", "items": {"types": "object"}}}, "required": ["table_columns"]}),

    ("select_query", "Select Query", "Execute a SELECT query on the database. Only SELECT statements are allowed. Use get_database_schema first to understand the available tables and columns.",
     {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"], "additionalProperties": False},
     {"type": "object", "properties": {"query_result": {"type": "array", "items": {"types": "object"}}}, "required": ["query_result"]})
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

for name, title, desc, ins, outs in common_tools:
    TOOLS[name] = ToolSpec(
        name=name,
        title=title,
        description=desc,
        input_schema=ins,
        output_schema=outs,
        handler=handlers[name],
    )