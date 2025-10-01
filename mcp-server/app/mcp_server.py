import asyncio, json, os, time, uuid
from typing import Any, Dict
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse, PlainTextResponse
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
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
    return {"status":"ok"}

@app.get("/metrics")
def metrics():
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)

def _request_id() -> str:
    return uuid.uuid4().hex[:12]

@app.post("/v1/chat/completions")
async def chat_completions(req: Request):
    t0 = time.perf_counter()
    rid = _request_id()
    payload: Dict[str, Any] = await req.json()
    messages = payload.get("messages", [])
    tools = payload.get("tools")
    tool_choice = payload.get("tool_choice")
    stream = bool(payload.get("stream", True))
    extra = {k: v for k, v in payload.items()
             if k not in {"messages","tools","tool_choice","model","stream"}}

    async def stream_gen():
        try:
            async for chunk in PROVIDER.chat(messages, tools=tools, tool_choice=tool_choice, stream=True, **extra):
                # chunk["sse"] already includes proper 'data: ...' lines from the runtime
                yield chunk["sse"]
        finally:
            pass

    try:
        if stream:
            resp = StreamingResponse(stream_gen(), media_type="text/event-stream")
            code = 200
        else:
            result = await PROVIDER.chat(messages, tools=tools, tool_choice=tool_choice, stream=False, **extra)
            resp = JSONResponse(result)
            code = 200
        return resp
    finally:
        LATENCY.labels("/v1/chat/completions", "POST").observe(time.perf_counter() - t0)
        REQ_COUNTER.labels("/v1/chat/completions","POST",str(200)).inc()
