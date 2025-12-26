"""
SQL and file-backed sensor tools for MCP.

This module exposes sensor-related tools with a uniform interface and
selects the backing data source via environment variables.
"""

from __future__ import annotations
import json
from typing import Any, Dict
import asyncio

from .spec import ToolSpec

def _sql_imports():
    """
    Import SQL helpers lazily to avoid hard dependencies in file mode.
    """
    from database.database_manager import (
        get_database_schema_tables,
        llm_select_query,
    )
    return get_database_schema_tables, llm_select_query

async def _sql_get_database_schema_tables(_: Dict[str, Any]) -> Dict[str, Any]:
    """
    Retrieve database schema columns for all tables.

    Converts the flat list of dicts into a grouped list of dicts with table name and columns.
    """
    get_database_schema_tables, _ = _sql_imports()
    flat_schema = asyncio.to_thread(get_database_schema_tables()) or []

    tables_map = {}
    for item in flat_schema:
        t_name = item.get("table", "unknown")
        if t_name not in tables_map:
            tables_map[t_name] = {
                "table_name": t_name,
                "columns": []
            }

        tables_map[t_name]["columns"].append({
            "column_name": item.get("column"),
            "data_type": item.get("type")
        })

    grouped_schema = list(tables_map.values())
    return {
        "content": [{"type": "text", "text": f"Retrieved schema for {len(grouped_schema)} table columns"}],
        "structuredContent": {"table_columns": grouped_schema},
    }

async def _sql_select_query(args: Dict[str, Any]) -> Dict[str, Any]:
    """
    Execute a read-only SELECT query and return rows.
    """
    _, llm_select_query = _sql_imports()
    query = args.get("query") or ""
    query_result = await asyncio.to_thread(llm_select_query, query)
    return {
        "content": [{"type": "text", "text": f"Query executed successfully, returned {len(query_result)} rows"}],
        "structuredContent": {"query_result": query_result},
    }


def _schemas() -> Dict[str, Dict[str, Any]]:
    """
    Return input/output JSON Schemas used by all tools.
    """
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
    return [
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
