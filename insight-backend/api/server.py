# api/server.py
import asyncio
import json
from typing import List, Dict, Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from config import FEATURES, EXPLAIN_PROVIDER
from inference.engine import AnomalyEngine
from explanation.templates import explain as template_explain
from explanation.mcp_client import generate_explanation_async
from opcua_client.streamer import Streamer

app = FastAPI(title="Insight Backend", version="0.2.0",
              description="Live anomaly streaming (SSE/WS) + LLM explanations (local MCP)")

ENGINE = AnomalyEngine()
STREAMER = Streamer(ENGINE)

# ---------- Pydantic models ----------
class DetectRequest(BaseModel):
    equipment_id: str = Field(..., examples=["Equipment_1"])
    features: List[str] = Field(default=FEATURES, description="Feature order used in samples")
    samples: List[Dict[str, float]] = Field(..., description="List of {feature:value} dicts (time-ordered)")

class DetectResponse(BaseModel):
    equipment_id: str
    anomaly: bool
    score: float
    threshold: float
    per_feature: Dict[str, float]
    seq_len: int

class ExplainRequest(BaseModel):
    equipment_id: str
    per_feature: Dict[str, float]
    score: float
    threshold: float
    recent: Optional[Dict[str, float]] = None

# ---------- Lifespan: start/stop background streamer ----------
@app.on_event("startup")
async def _startup():
    # attach SSE/WS broadcast sinks
    STREAMER.subscribe(_broadcast_event)
    await STREAMER.start()

@app.on_event("shutdown")
async def _shutdown():
    await STREAMER.stop()

# ---------- Simple in-process pub/sub for SSE + WS ----------
_sse_subscribers: set[asyncio.Queue[str]] = set()
_ws_subscribers: set[WebSocket] = set()
_heartbeat_interval = 15.0

async def _broadcast_event(ev: dict):
    data = f"data: {json.dumps(ev, separators=(',',':'))}\n\n"
    for q in list(_sse_subscribers):
        try:
            q.put_nowait(data)
        except Exception:
            _sse_subscribers.discard(q)

    # best-effort WS broadcast
    dead: list[WebSocket] = []
    for ws in list(_ws_subscribers):
        try:
            await ws.send_text(json.dumps(ev))
        except Exception:
            dead.append(ws)
    for ws in dead:
        _ws_subscribers.discard(ws)

# ---------- REST ----------
@app.get("/status")
def status():
    return {
        "ok": True,
        "features": ENGINE.features,
        "seq_len": ENGINE.seq_len,
        "threshold": ENGINE.threshold,
        "explain_provider": EXPLAIN_PROVIDER
    }

@app.post("/detect", response_model=DetectResponse)
def detect(req: DetectRequest):
    assert req.features == ENGINE.features, "Feature order mismatch"
    result = ENGINE.score_batch(req.samples)
    return DetectResponse(
        equipment_id=req.equipment_id,
        anomaly=result["anomaly"],
        score=result["score"],
        threshold=result["threshold"],
        per_feature=result["per_feature"],
        seq_len=result["seq_len"]
    )

@app.post("/explain")
async def explain_endpoint(req: ExplainRequest):
    if EXPLAIN_PROVIDER == "mcp":
        txt = await generate_explanation_async(req.equipment_id, req.per_feature, req.score, req.threshold, req.recent)
        return {"equipment_id": req.equipment_id, "message": txt}
    else:
        return template_explain(req.equipment_id, req.per_feature, req.score, req.threshold, req.recent)

# ---------- SSE ----------
@app.get("/stream/sse")
async def stream_sse():
    """
    Server-Sent Events endpoint. Each connect gets its own queue.
    """
    q: asyncio.Queue[str] = asyncio.Queue(maxsize=100)
    _sse_subscribers.add(q)

    async def event_gen():
        try:
            # initial hello
            yield "event: hello\ndata: {\"ok\":true}\n\n"
            # heartbeat loop
            async def heartbeat():
                while True:
                    await asyncio.sleep(_heartbeat_interval)
                    try:
                        q.put_nowait(": keep-alive\n\n")  # comment frame
                    except Exception:
                        break
            hb_task = asyncio.create_task(heartbeat())
            while True:
                chunk = await q.get()
                yield chunk
        finally:
            _sse_subscribers.discard(q)

    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
        "Content-Type": "text/event-stream",
    }
    return StreamingResponse(event_gen(), headers=headers)

# ---------- WebSocket ----------
@app.websocket("/stream/ws")
async def stream_ws(ws: WebSocket):
    await ws.accept()
    _ws_subscribers.add(ws)
    try:
        # echo ping/pong or ignore messages
        while True:
            try:
                await ws.receive_text()
            except WebSocketDisconnect:
                break
    finally:
        _ws_subscribers.discard(ws)
