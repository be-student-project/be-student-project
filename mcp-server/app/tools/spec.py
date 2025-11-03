"""
Tool specification primitives for MCP tools.
"""

from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict
from jsonschema import validate


@dataclass
class ToolSpec:
    """
    Tool metadata, schemas, and async handler for MCP tools.
    """
    name: str
    title: str
    description: str
    input_schema: Dict[str, Any]
    output_schema: Dict[str, Any]
    handler: Callable[[Dict[str, Any]], Awaitable[Dict[str, Any]]]

    def as_mcp_dict(self) -> Dict[str, Any]:
        """
        Return the MCP tool descriptor as a JSON-serializable dict.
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
    Validate tool arguments against the declared JSON Schema.
    """
    validate(instance=args, schema=tool.input_schema)
