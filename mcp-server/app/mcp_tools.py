# mcp_tools.py
from __future__ import annotations
from typing import Any, Awaitable, Callable, Dict, Optional
from jsonschema import validate, ValidationError
from data_source import build_source
from database.database_manager import (
    get_all_sensors, get_sensor, get_sensor_readings
)

ToolHandler = Callable[[Dict[str, Any]], Awaitable[Dict[str, Any]]]
MODE, FILESRC = build_source()

class ToolDef:
    def __init__(
        self,
        name: str,
        title: str,
        description: str,
        input_schema: Dict[str, Any],
        output_schema: Optional[Dict[str, Any]],
        handler: ToolHandler,
    ):
        self.name = name
        self.title = title
        self.description = description
        self.input_schema = input_schema
        self.output_schema = output_schema
        self.handler = handler

    def as_mcp_dict(self) -> Dict[str, Any]:
        d = {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "inputSchema": self.input_schema,
        }
        if self.output_schema:
            d["outputSchema"] = self.output_schema
        return d

# ---------- Handlers ----------

# list
async def _list_sensors_handler(args: Dict[str, Any]) -> Dict[str, Any]:
    if MODE == "db":
        from database.database_manager import get_all_sensors
        sensors = get_all_sensors()
    else:
        sensors = FILESRC.list_sensors()
    return {"content": [{"type": "text", "text": f"Found {len(sensors)} sensors."}],
            "structuredContent": {"sensors": sensors}}

# get_sensor
async def _get_sensor_handler(args: Dict[str, Any]) -> Dict[str, Any]:
    sid = int(args["sensor_id"])
    if MODE == "db":
        from database.database_manager import get_sensor
        s = get_sensor(sid)
    else:
        s = FILESRC.get_sensor(sid)
    if s is None:
        return {"content": [{"type": "text", "text": f"Sensor {sid} not found"}], "isError": True}
    return {"content": [{"type": "text", "text": f"Sensor {sid}: {s}"}],
            "structuredContent": {"sensor": s}}

# get_sensor_readings
async def _get_sensor_readings_handler(args: Dict[str, Any]) -> Dict[str, Any]:
    sid = int(args["sensor_id"])
    start = args.get("start")
    end   = args.get("end")
    if MODE == "db":
        from database.database_manager import get_sensor_readings
        rows = get_sensor_readings(sid, start or "", end or "")
        if rows is None:
            return {"content": [{"type": "text", "text": "Invalid time range (timezone mismatch)."}], "isError": True}
    else:
        rows = FILESRC.get_sensor_readings(sid, start, end)
    return {"content": [{"type": "text", "text": f"Returned {len(rows)} rows."}],
            "structuredContent": {"readings": rows}}

# ---------- Schemas ----------

_list_in = {"type": "object", "properties": {}, "additionalProperties": False}
_list_out = {
    "type": "object",
    "properties": {"sensors": {"type": "array", "items": {"type": "object"}}},
    "required": ["sensors"],
}

_get_in = {
    "type": "object",
    "properties": {"sensor_id": {"type": "integer"}},
    "required": ["sensor_id"],
    "additionalProperties": False,
}
_get_out = {
    "type": "object",
    "properties": {"sensor": {"type": "object"}},
    "required": ["sensor"],
}

_get_readings_in = {
    "type": "object",
    "properties": {
        "sensor_id": {"type": "integer"},
        "start": {"type": "string", "description": "YYYY-mm-dd HH:MM:SS±HH:MM"},
        "end": {"type": "string", "description": "YYYY-mm-dd HH:MM:SS±HH:MM"},
    },
    "required": ["sensor_id"],
    "additionalProperties": False,
}
_get_readings_out = {
    "type": "object",
    "properties": {"readings": {"type": "array", "items": {"type": "object"}}},
    "required": ["readings"],
}

# ---------- Registry ----------

TOOLS: Dict[str, ToolDef] = {
    "list_sensors": ToolDef(
        name="list_sensors",
        title="List Sensors",
        description="Return all sensors defined in the DB.",
        input_schema=_list_in,
        output_schema=_list_out,
        handler=_list_sensors_handler,
    ),
    "get_sensor": ToolDef(
        name="get_sensor",
        title="Get Sensor",
        description="Return a single sensor record by sensor_id.",
        input_schema=_get_in,
        output_schema=_get_out,
        handler=_get_sensor_handler,
    ),
    "get_sensor_readings": ToolDef(
        name="get_sensor_readings",
        title="Get Sensor Readings",
        description="Return readings for sensor_id between optional start and end.",
        input_schema=_get_readings_in,
        output_schema=_get_readings_out,
        handler=_get_sensor_readings_handler,
    ),
}

def validate_args(tool: ToolDef, args: Dict[str, Any]) -> None:
    validate(instance=args, schema=tool.input_schema)
