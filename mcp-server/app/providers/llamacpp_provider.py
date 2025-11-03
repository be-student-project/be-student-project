from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any, Dict, List, Optional, Union

from llama_cpp import Llama

from .base import LlmProvider, ChatMessage, ChatResult


class LlamaCppProvider(LlmProvider):
    """
    In-process llama.cpp provider using the llama-cpp-python bindings.

    This provider avoids any OpenAI-compatible HTTP server or SSE framing.
    It runs inference locally via the Llama class and returns standard Python dicts.
    """

    def __init__(
        self,
        model_path: str,
        *,
        chat_format: Optional[str] = None,
        n_ctx: int = 4096,
        n_gpu_layers: int = 0,
        n_threads: Optional[int] = None,
        **llama_kwargs: Any,
    ) -> None:
        """
        Initialize the local llama.cpp engine.

        Parameters
        ----------
        model_path
            Filesystem path to the GGUF model.
        chat_format
            Optional chat template name for system/user/assistant formatting.
        n_ctx
            Context window size in tokens.
        n_gpu_layers
            Number of layers to offload to GPU when available.
        n_threads
            Optional CPU thread count.
        llama_kwargs
            Additional keyword arguments forwarded to Llama().
        """
        self.llm = Llama(
            model_path=model_path,
            chat_format=chat_format,
            n_ctx=n_ctx,
            n_gpu_layers=n_gpu_layers,
            n_threads=n_threads,
            **llama_kwargs,
        )

    async def chat(
        self,
        messages: List[ChatMessage],
        *,
        tools: Optional[List[Dict[str, Any]]] = None,
        tool_choice: Optional[Union[str, Dict[str, Any]]] = None,
        stream: bool = True,
        **kw: Any,
    ) -> Union[ChatResult, AsyncIterator[Dict[str, Any]]]:
        """
        Execute a chat completion locally via llama-cpp-python.

        Returns a ChatResult when stream is False. When stream is True, returns
        an async iterator yielding incremental chunk dicts produced by the model.
        """
        args: Dict[str, Any] = {"messages": messages, "stream": stream}
        if tools is not None:
            args["tools"] = tools
        if tool_choice is not None:
            args["tool_choice"] = tool_choice
        args.update({k: v for k, v in kw.items() if v is not None})

        if not stream:
            return self.llm.create_chat_completion(**args)  # type: ignore[no-any-return]

        async def _stream() -> AsyncIterator[Dict[str, Any]]:
            for item in self.llm.create_chat_completion(**args):  # type: ignore[misc]
                yield item

        return _stream()
