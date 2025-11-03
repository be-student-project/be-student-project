from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Any, Dict, List, Optional, TypedDict, Union, Literal


class ToolCall(TypedDict, total=False):
    """
    Structured representation of a model-invoked function call.
    """
    id: str
    type: Literal["function"]
    function: Dict[str, Any]


class ChatMessage(TypedDict, total=False):
    """
    Chat message payload compatible with assistant-style providers.
    """
    role: Literal["system", "user", "assistant", "tool"]
    content: Union[str, List[Dict[str, Any]]]
    name: Optional[str]
    tool_call_id: Optional[str]
    tool_calls: Optional[List[ToolCall]]


Chunk = Dict[str, Any]
ChatResult = Dict[str, Any]


class LlmProvider(ABC):
    """
    Abstract interface for Large Language Model providers.

    Implementations must return a complete ChatResult when stream is False.
    When stream is True, implementations must return an AsyncIterator yielding
    incremental Chunk objects suitable for progressive consumption.
    """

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
        """
        Execute a chat completion request.

        Parameters
        ----------
        messages
            Ordered conversation turns including roles and content.
        tools
            Optional tool descriptors the model may call.
        tool_choice
            Optional directive for tool selection strategy.
        stream
            If True, return an AsyncIterator of Chunk; otherwise return ChatResult.
        kwargs
            Provider-specific optional arguments.

        Returns
        -------
        Union[ChatResult, AsyncIterator[Chunk]]
            A full result when stream is False, or an async iterator when True.
        """
        ...
