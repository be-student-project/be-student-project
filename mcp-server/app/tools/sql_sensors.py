"""
SQL and file-backed sensor tools for MCP.

This module exposes sensor-related tools with a uniform interface and
selects the backing data source via environment variables.

Environment:
- DATA_SOURCE: "sql" or "file". Defaults to "sql".
- MOCK_FILE: Path to JSON file used when DATA_SOURCE="file".
"""

from __future__ import annotations
import json
from typing import Any, Dict, List, Optional
from datetime import datetime

from tools.spec import ToolSpec
from config import data_source as get_data_source_config

_ds_config = get_data_source_config()
DATA_SOURCE = _ds_config["data_source"]
MOCK_FILE = _ds_config["mock_file"]


def _parse_dt(dt_str: Optional[str]) -> Optional[datetime]:
    """
    Parse a timestamp string in accepted formats into a datetime or None.
    """
    if not dt_str:
        return None
    s = dt_str.replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S%z", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def _file_state() -> Dict[str, Any]:
    """
    Load and cache file-backed sensor data.
    """
    cache_key = "_FILE_STATE_CACHE"
    if cache_key in globals():
        return globals()[cache_key]

    with open(MOCK_FILE, "r", encoding="utf-8") as f:
        blob = json.load(f)

    sensors = blob.get("sensors", [])
    readings: List[Dict[str, Any]] = []
    for r in blob.get("readings", []):
        d = r.get("date")
        if isinstance(d, str):
            d = d.replace("T", " ")
        readings.append(
            {
                "id": r.get("id"),
                "sensor_id": r.get("sensor_id"),
                "date": d,
                "value": float(r.get("value")),
            }
        )

    globals()[cache_key] = {"sensors": sensors, "readings": readings}
    return globals()[cache_key]


async def _file_list_sensors(_: Dict[str, Any]) -> Dict[str, Any]:
    """
    List sensors from a JSON file.
    """
    st = _file_state()
    return {
        "content": [{"type": "text", "text": f"Found {len(st['sensors'])} sensors."}],
        "structuredContent": {"sensors": st["sensors"]},
    }


async def _file_get_sensor(args: Dict[str, Any]) -> Dict[str, Any]:
    """
    Get a single sensor from a JSON file by sensor_id.
    """
    st = _file_state()
    sid = int(args["sensor_id"])
    s = next((x for x in st["sensors"] if int(x.get("id")) == sid), None)
    if not s:
        return {"content": [{"type": "text", "text": f"Sensor {sid} not found"}], "isError": True}
    return {
        "content": [{"type": "text", "text": f"Sensor[{sid}] {s.get('name')}"}],
        "structuredContent": {"sensor": s},
    }


async def _file_get_sensor_readings(args: Dict[str, Any]) -> Dict[str, Any]:
    """
    Get readings for a sensor from a JSON file between optional start and end.
    """
    st = _file_state()
    sid = int(args["sensor_id"])
    start = _parse_dt(args.get("start"))
    end = _parse_dt(args.get("end"))
    rows = [r for r in st["readings"] if int(r["sensor_id"]) == sid]
    if start:
        rows = [r for r in rows if (_parse_dt(r["date"]) or datetime.min) >= start]
    if end:
        rows = [r for r in rows if (_parse_dt(r["date"]) or datetime.max) <= end]
    return {
        "content": [{"type": "text", "text": f"{len(rows)} readings for sensor {sid}"}],
        "structuredContent": {"readings": rows},
    }


def _sql_imports():
    """
    Import SQL helpers lazily to avoid hard dependencies in file mode.
    """
    from database.database_manager import (
        get_all_sensors,
        get_sensor,
        get_sensor_readings,
        get_database_schema_tables,
        llm_select_query,
    )
    return get_all_sensors, get_sensor, get_sensor_readings, get_database_schema_tables, llm_select_query


async def _sql_list_sensors(_: Dict[str, Any]) -> Dict[str, Any]:
    """
    List sensors from the SQL database.
    """
    get_all_sensors, _, _, _, _ = _sql_imports()
    sensors = get_all_sensors()
    return {
        "content": [{"type": "text", "text": f"Found {len(sensors)} sensors."}],
        "structuredContent": {"sensors": sensors},
    }


async def _sql_get_sensor(args: Dict[str, Any]) -> Dict[str, Any]:
    """
    Get a single sensor from the SQL database by sensor_id.
    """
    _, get_sensor, _, _, _ = _sql_imports()
    s = get_sensor(int(args["sensor_id"]))
    return {
        "content": [{"type": "text", "text": f"Sensor[{s.get('id')}] {s.get('name')}"}],
        "structuredContent": {"sensor": s},
    }


async def _sql_get_sensor_readings(args: Dict[str, Any]) -> Dict[str, Any]:
    """
    Get readings for a sensor from the SQL database between optional start and end.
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
    Retrieve database schema columns for all tables.
    """
    _, _, _, get_database_schema_tables, _ = _sql_imports()
    schema = get_database_schema_tables() or []
    return {
        "content": [{"type": "text", "text": f"Retrieved schema for {len(schema)} table columns"}],
        "structuredContent": {"table_columns": schema},
    }


async def _sql_select_query(args: Dict[str, Any]) -> Dict[str, Any]:
    """
    Execute a read-only SELECT query and return rows.
    """
    _, _, _, _, llm_select_query = _sql_imports()
    query = args.get("query") or ""
    query_result = llm_select_query(query)
    return {
        "content": [{"type": "text", "text": f"Query executed successfully, returned {len(query_result)} rows"}],
        "structuredContent": {"query_result": query_result},
    }


def _schemas() -> Dict[str, Dict[str, Any]]:
    """
    Return input/output JSON Schemas used by all tools.
    """
    list_sensors_in = {"type": "object", "properties": {}, "additionalProperties": False}
    list_sensors_out = {
        "type": "object",
        "properties": {"sensors": {"type": "array", "items": {"type": "object"}}},
        "required": ["sensors"],
        "additionalProperties": False,
    }

    get_sensor_in = {
        "type": "object",
        "properties": {"sensor_id": {"type": "integer"}},
        "required": ["sensor_id"],
        "additionalProperties": False,
    }
    get_sensor_out = {
        "type": "object",
        "properties": {"sensor": {"type": "object"}},
        "required": ["sensor"],
        "additionalProperties": False,
    }

    get_readings_in = {
        "type": "object",
        "properties": {
            "sensor_id": {"type": "integer"},
            "start": {"type": "string"},
            "end": {"type": "string"},
        },
        "required": ["sensor_id"],
        "additionalProperties": False,
    }
    get_readings_out = {
        "type": "object",
        "properties": {"readings": {"type": "array", "items": {"type": "object"}}},
        "required": ["readings"],
        "additionalProperties": False,
    }

    schema_tables_in = {"type": "object", "properties": {}, "additionalProperties": False}
    schema_tables_out = {
        "type": "object",
        "properties": {"table_columns": {"type": "array", "items": {"type": "object"}}},
        "required": ["table_columns"],
        "additionalProperties": False,
    }

    select_query_in = {
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
        "additionalProperties": False,
    }
    select_query_out = {
        "type": "object",
        "properties": {"query_result": {"type": "array", "items": {"type": "object"}}},
        "required": ["query_result"],
        "additionalProperties": False,
    }

    return {
        "list_sensors_in": list_sensors_in,
        "list_sensors_out": list_sensors_out,
        "get_sensor_in": get_sensor_in,
        "get_sensor_out": get_sensor_out,
        "get_readings_in": get_readings_in,
        "get_readings_out": get_readings_out,
        "schema_tables_in": schema_tables_in,
        "schema_tables_out": schema_tables_out,
        "select_query_in": select_query_in,
        "select_query_out": select_query_out,
    }


def get_tools() -> list[ToolSpec]:
    """
    Build and return ToolSpec instances for the active data source.
    """
    s = _schemas()

    if DATA_SOURCE == "file":
        return [
            ToolSpec(
                name="list_sensors",
                title="List Sensors",
                description="Return all sensors defined in the file data source.",
                input_schema=s["list_sensors_in"],
                output_schema=s["list_sensors_out"],
                handler=_file_list_sensors,
            ),
            ToolSpec(
                name="get_sensor",
                title="Get Sensor",
                description="Return a single sensor record by sensor_id.",
                input_schema=s["get_sensor_in"],
                output_schema=s["get_sensor_out"],
                handler=_file_get_sensor,
            ),
            ToolSpec(
                name="get_sensor_readings",
                title="Get Sensor Readings",
                description="Return readings for a sensor between optional start and end.",
                input_schema=s["get_readings_in"],
                output_schema=s["get_readings_out"],
                handler=_file_get_sensor_readings,
            ),
        ]

    return [
        ToolSpec(
            name="list_sensors",
            title="List Sensors",
            description="Return all sensors from the database.",
            input_schema=s["list_sensors_in"],
            output_schema=s["list_sensors_out"],
            handler=_sql_list_sensors,
        ),
        ToolSpec(
            name="get_sensor",
            title="Get Sensor",
            description="Return a single sensor record by sensor_id.",
            input_schema=s["get_sensor_in"],
            output_schema=s["get_sensor_out"],
            handler=_sql_get_sensor,
        ),
        ToolSpec(
            name="get_sensor_readings",
            title="Get Sensor Readings",
            description="Return readings for a sensor between optional start and end.",
            input_schema=s["get_readings_in"],
            output_schema=s["get_readings_out"],
            handler=_sql_get_sensor_readings,
        ),
        ToolSpec(
            name="get_database_schema_tables",
            title="Get Database Schema Tables",
            description="Return database schema including tables and columns for read-only queries.",
            input_schema=s["schema_tables_in"],
            output_schema=s["schema_tables_out"],
            handler=_sql_get_database_schema_tables,
        ),
        ToolSpec(
            name="select_query",
            title="Select Query",
            description="Execute a read-only SELECT query and return rows.",
            input_schema=s["select_query_in"],
            output_schema=s["select_query_out"],
            handler=_sql_select_query,
        ),
    ]
