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
    from database_manager import (
        get_database_tables,
        get_table_schema,
        llm_select_query,
    )
    return get_database_tables, get_table_schema, llm_select_query

async def _sql_list_tables(_: Dict[str, Any]) -> Dict[str, Any]:
    """
    Retrieve a list of all table names in the database.
    """
    get_database_tables, _, _ = _sql_imports()

    tables = await asyncio.to_thread(get_database_tables) or []

    return {
        "content": [{"type": "text", "text": f"Found {len(tables)} tables."}],
        "structuredContent": {"tables": tables},
    }

async def _sql_get_table_schema(args: Dict[str, Any]) -> Dict[str, Any]:
    """
    Retrieve column definitions for a specific table.
    """
    _, get_table_schema, _ = _sql_imports()
    table_name = args.get("table_name", "")

    columns = await asyncio.to_thread(get_table_schema, table_name) or []

    return {
        "content": [{"type": "text", "text": f"Retrieved schema for table '{table_name}' ({len(columns)} columns)."}],
        "structuredContent": {"columns": columns},
    }

async def _sql_select_query(args: Dict[str, Any]) -> Dict[str, Any]:
    """
    Execute a read-only SELECT query and return rows.
    """
    _, _, llm_select_query = _sql_imports()
    query = args.get("query") or ""

    try:
        query_result = await asyncio.to_thread(llm_select_query, query)
        return {
            "content": [{"type": "text", "text": f"Query executed successfully, returned {len(query_result)} rows"}],
            "structuredContent": {"query_result": query_result},
        }
    except Exception as e:
        return {
            "content": [{"type": "text", "text": f"SQL Error: {str(e)}\nHint: Check available tables with list_tables and a specific table schema with get_table_schema."}],
            "isError": True
        }


def _schemas() -> Dict[str, Dict[str, Any]]:
    """
    Return input/output JSON Schemas used by all tools.
    """
    list_tables_in = {
        "type": "object",
        "properties": {},
        "additionalProperties": False
    }
    list_tables_out = {
        "type": "object",
        "properties": {"tables": {"type": "array", "items": {"type": "string"}}},
        "required": ["tables"],
        "additionalProperties": False,
    }

    get_table_schema_in = {
        "type": "object",
        "properties": {"table_name": {"type": "string"}},
        "required": ["table_name"],
        "additionalProperties": False,
    }
    get_table_schema_out = {
        "type": "object",
        "properties": {
            "columns": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "column": {"type": "string"},
                        "type": {"type": "string"}
                    }
                }
            }
        },
        "required": ["columns"],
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
        "list_tables_in": list_tables_in,
        "list_tables_out": list_tables_out,
        "get_table_schema_in": get_table_schema_in,
        "get_table_schema_out": get_table_schema_out,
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
            name="list_tables",
            title="List Tables",
            description="List all tables in the database.",
            input_schema=s["list_tables_in"],
            output_schema=s["list_tables_out"],
            handler=_sql_list_tables,
        ),
        ToolSpec(
            name="get_table_schema",
            title="Get Table Schema",
            description="Get the column definitions for a specific table. REQUIRED before selecting.",
            input_schema=s["get_table_schema_in"],
            output_schema=s["get_table_schema_out"],
            handler=_sql_get_table_schema,
        ),
        ToolSpec(
            name="select_query",
            title="Select Query",
            description="Execute a read-only SELECT query. WARNING: Call get_table_schema FIRST to check columns.",
            input_schema=s["select_query_in"],
            output_schema=s["select_query_out"],
            handler=_sql_select_query,
        ),
    ]