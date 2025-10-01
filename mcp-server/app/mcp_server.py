import os, sys, time, uuid, inspect
from typing import Any, Dict
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse, PlainTextResponse
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST

sys.path.append(os.path.dirname(__file__))
from providers.factory import build_provider

app = FastAPI()
PROVIDER = None

REQ_COUNTER = Counter("http_requests_total","HTTP requests",["path","method","code"])
LATENCY = Histogram("http_request_seconds","Request duration seconds",["path","method"])

@app.on_event("startup")
async def _startup():
    global PROVIDER
    PROVIDER = build_provider()

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/metrics")
def metrics():
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)

def _headers_sse() -> Dict[str, str]:
    return {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }

@app.post("/v1/chat/completions")
async def chat_completions(req: Request):
    t0 = time.perf_counter()
    payload: Dict[str, Any] = await req.json()
    messages = payload.get("messages", [])
    tools = payload.get("tools")
    tool_choice = payload.get("tool_choice")
    stream = bool(payload.get("stream", True))
    extra = {k: v for k, v in payload.items()
             if k not in {"messages","tools","tool_choice","model","stream"}}

    try:
        obj = PROVIDER.chat(messages, tools=tools, tool_choice=tool_choice, stream=stream, **extra)

        if stream:
            if inspect.isasyncgen(obj) or hasattr(obj, "__aiter__"):
                async def stream_gen():
                    async for event in obj:
                        yield event
                return StreamingResponse(stream_gen(), media_type="text/event-stream", headers=_headers_sse())

            if inspect.iscoroutine(obj):
                res = await obj
                if inspect.isasyncgen(res) or hasattr(res, "__aiter__"):
                    async def stream_gen2():
                        async for event in res:
                            yield event
                    return StreamingResponse(stream_gen2(), media_type="text/event-stream", headers=_headers_sse())
                return JSONResponse(res)

            return JSONResponse(obj)

        if inspect.iscoroutine(obj):
            data = await obj
        elif inspect.isasyncgen(obj) or hasattr(obj, "__aiter__"):
            async def _collect():
                chunks = []
                async for e in obj:
                    chunks.append(e)
                return {"raw": b"".join(chunks).decode("utf-8", "ignore")}
            data = await _collect()
        else:
            data = obj

        return JSONResponse(data)

    finally:
        LATENCY.labels("/v1/chat/completions", "POST").observe(time.perf_counter() - t0)
        REQ_COUNTER.labels("/v1/chat/completions","POST","200").inc()
