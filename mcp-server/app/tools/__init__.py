"""
Tools package containing discrete MCP tool implementations.
"""
from __future__ import annotations

from typing import Any, Dict

from .spec import ToolSpec, validate_args
from . import explain
from . import manual

TOOLS: Dict[str, ToolSpec] = {}

explain.register(TOOLS, ToolSpec)
manual.register(TOOLS, ToolSpec)

__all__ = ["TOOLS", "ToolSpec", "validate_args"]