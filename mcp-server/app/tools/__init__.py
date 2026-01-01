"""
Tools package containing discrete MCP tool implementations.
"""
"""
Tool registry initialization.
"""
from typing import Dict
from .spec import ToolSpec
from . import mcp_tools, explain, manual

TOOLS: Dict[str, ToolSpec] = {}


def register_all():
    for tool in mcp_tools.get_tools():
        TOOLS[tool.name] = tool

    if hasattr(explain, "register"):
        explain.register(TOOLS, ToolSpec)

    if hasattr(manual, "register"):
        manual.register(TOOLS, ToolSpec)

from jsonschema import validate


def validate_args(tool: ToolSpec, args: dict):
    if tool.input_schema:
        validate(instance=args, schema=tool.input_schema)


register_all()