import aiohttp
from typing import AsyncIterator, Dict, Any, List, Optional, Union
from .base import LlmProvider, ChatMessage, ChatResult, Chunk

class LlamaCppProvider(LlmProvider):
    def __init__(self, base_url: str, model: str, timeout: float = 60):
        self.base_url, self.model, self.timeout = base_url.rstrip("/"), model, timeout

    async def chat(
        self, messages: List[ChatMessage], *, tools=None, tool_choice=None, stream=True, **kw
    ) -> Union[ChatResult, AsyncIterator[Chunk]]:
        url = f"{self.base_url}/v1/chat/completions"
        payload: Dict[str, Any] = {"model": self.model, "messages": messages, "stream": stream}
        if tools is not None:
            payload["tools"] = tools
        if tool_choice is not None:
            payload["tool_choice"] = tool_choice
        session_timeout = aiohttp.ClientTimeout(total=self.timeout)
        session = aiohttp.ClientSession(timeout=session_timeout)
        if stream:
            async def gen():
                async with session.post(url, json=payload) as resp:
                    async for line in resp.content:
                        yield {"sse": line.decode("utf-8", "ignore")}
                await session.close()
            return gen()
        else:
            async with session.post(url, json=payload) as resp:
                data = await resp.json()
            await session.close()
            return data
