import os, aiohttp, json
from typing import AsyncIterator, Dict, Any, List, Optional, Union
from .base import LlmProvider, ChatMessage, ChatResult, Chunk

class LlamaCppProvider(LlmProvider):
    def __init__(self, base_url: str, model: str, timeout: float = 120):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = aiohttp.ClientTimeout(total=timeout)

    async def chat(
        self, messages: List[ChatMessage], *, tools=None, tool_choice=None, stream=True, **kw
    ) -> Union[ChatResult, AsyncIterator[Chunk]]:
        url = f"{self.base_url}/v1/chat/completions"
        payload: Dict[str, Any] = {"model": self.model, "messages": messages, "stream": stream}
        if tools is not None:
            payload["tools"] = tools
        if tool_choice is not None:
            payload["tool_choice"] = tool_choice
        payload.update({k: v for k, v in kw.items() if v is not None})

        session = aiohttp.ClientSession(timeout=self.timeout)
        if stream:
            async def gen() -> AsyncIterator[Chunk]:
                try:
                    async with session.post(url, json=payload) as resp:
                        async for line in resp.content:
                            yield {"sse": line.decode("utf-8", "ignore")}
                finally:
                    await session.close()
            return gen()
        else:
            async with session.post(url, json=payload) as resp:
                data = await resp.json()
            await session.close()
            return data
