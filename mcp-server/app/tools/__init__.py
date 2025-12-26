"""
Tools package containing discrete MCP tool implementations.
"""
from __future__ import annotations

from typing import Dict

from .spec import ToolSpec, validate_args
from . import explain
from . import manual
from . import mcp_tools

TOOLS: Dict[str, ToolSpec] = {}

explain.register(TOOLS, ToolSpec)
manual.register(TOOLS, ToolSpec)

for t in mcp_tools.get_tools():
    TOOLS[t.name] = t

__all__ = ["TOOLS", "ToolSpec", "validate_args"]