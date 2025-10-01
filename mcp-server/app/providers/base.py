from __future__ import annotations
from abc import ABC, abstractmethod
from typing import AsyncIterator, Dict, List, Optional, Union, Literal, Any, TypedDict

class ToolCall(TypedDict, total=False):
    id: str
    type: Literal["function"]
    function: Dict[str, Any]  # {"name": str, "arguments": str(JSON)}

class ChatMessage(TypedDict, total=False):
    role: Literal["system", "user", "assistant", "tool"]
    content: Union[str, List[Dict[str, Any]]]
    name: Optional[str]
    tool_call_id: Optional[str]
    tool_calls: Optional[List[ToolCall]]

Chunk = Dict[str, Any]
ChatResult = Dict[str, Any]

class LlmProvider(ABC):
    @abstractmethod
    async def chat(
        self,
        messages: List[ChatMessage],
        *,
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_choice: Optional[Union[str, Dict[str, Any]]] = None,
        stream: bool = True,
        **kwargs: Any,
    ) -> Union[ChatResult, AsyncIterator[Chunk]]:
        ...
