import aiohttp
from typing import AsyncIterator, Dict, Any, List, Optional, Union
from .base import LlmProvider, ChatMessage, ChatResult

class LlamaCppProvider(LlmProvider):
    def __init__(self, base_url: str, model: str, timeout: float = 120):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = aiohttp.ClientTimeout(total=timeout)

    async def chat(
        self,
        messages: List[ChatMessage],
        *,
        tools=None,
        tool_choice=None,
        stream: bool = True,
        **kw,
    ) -> Union[ChatResult, AsyncIterator[bytes]]:
        """
        stream=True  -> returns an async generator yielding well-formed SSE events (bytes ending with b"\\n\\n")
        stream=False -> returns a parsed JSON result (dict)
        """
        url = f"{self.base_url}/v1/chat/completions"
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": stream,
        }
        if tools is not None:
            payload["tools"] = tools
        if tool_choice is not None:
            payload["tool_choice"] = tool_choice
        payload.update({k: v for k, v in kw.items() if v is not None})

        session = aiohttp.ClientSession(timeout=self.timeout)

        if stream:
            # IMPORTANT: return an async *generator object* (not a coroutine)
            async def _stream() -> AsyncIterator[bytes]:
                buf_lines: list[bytes] = []
                try:
                    async with session.post(url, json=payload) as resp:
                        while True:
                            line: bytes = await resp.content.readline()
                            if not line:
                                break
                            if line.endswith(b"\r\n"):
                                line = line[:-2] + b"\n"
                            if line == b"\n":
                                event = b"".join(buf_lines) + b"\n"
                                buf_lines.clear()
                                yield event + b"\n"
                            else:
                                buf_lines.append(line)
                        if buf_lines:
                            yield b"".join(buf_lines) + b"\n\n"
                finally:
                    await session.close()

            return _stream()
        else:
            try:
                async with session.post(url, json=payload) as resp:
                    data = await resp.json()
                return data
            finally:
                await session.close()
