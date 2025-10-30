import asyncio
import json
import base64
from typing import List, Dict, Optional
import logging

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from config import FEATURES, EXPLAIN_PROVIDER
from inference.engine import AnomalyEngine
from explanation.templates import explain as template_explain
from explanation.mcp_client import generate_explanation_async, stream_explanation_sse
from opcua_client.streamer import Streamer

app = FastAPI(
    title="Insight Backend",
    version="0.2.1",
    description="Live anomaly streaming (SSE/WS) + LLM explanations (local MCP)"
)

ENGINE = AnomalyEngine()
STREAMER = Streamer(ENGINE)
logger = logging.getLogger("insight.api")

# ---------- Pydantic models  ----------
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

class ExplainStreamRequest(ExplainRequest):
    """Identical payload to ExplainRequest, used for the streaming endpoint."""
    pass

# ---------- Lifespan: start/stop background streamer ----------
@app.on_event("startup")
async def _startup():
    STREAMER.subscribe(_broadcast_event)
    try:
        await STREAMER.start()
    except Exception as e:
        logging.exception("OPC UA streamer failed to start; continuing without streaming: %s", e)

@app.on_event("shutdown")
async def _shutdown():
    await STREAMER.stop()

# ---------- Simple in-process pub/sub for SSE + WS ----------
_sse_subscribers: set[asyncio.Queue[str]] = set()
_ws_subscribers: set[WebSocket] = set()
_heartbeat_interval = 15.0

async def _broadcast_event(ev: dict):
    data = f"data: {json.dumps(ev, separators=(',',':'))}\n\n"
    # SSE
    for q in list(_sse_subscribers):
        try:
            q.put_nowait(data)
        except Exception:
            _sse_subscribers.discard(q)
    # WebSocket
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
    """
    Non-streaming explanation. Always returns 200 with either:
      { equipment_id, message }  OR  { equipment_id, message, error }
    """
    if EXPLAIN_PROVIDER == "mcp":
        try:
            txt = await generate_explanation_async(
                req.equipment_id, req.per_feature, req.score, req.threshold, req.recent
            )
            return {"equipment_id": req.equipment_id, "message": txt}
        except Exception as e:
            logger.exception("MCP /explain failed")
            fallback = template_explain(
                req.equipment_id, req.per_feature, req.score, req.threshold, req.recent
            )["message"]
            return {"equipment_id": req.equipment_id, "message": fallback, "error": str(e)}
    else:
        return template_explain(
            req.equipment_id, req.per_feature, req.score, req.threshold, req.recent
        )

# ---------- SSE: anomaly event stream ----------
@app.get("/stream/sse")
async def stream_sse():
    q: asyncio.Queue[str] = asyncio.Queue(maxsize=100)
    _sse_subscribers.add(q)

    async def event_gen():
        try:
            yield "event: hello\ndata: {\"ok\":true}\n\n"
            async def heartbeat():
                while True:
                    await asyncio.sleep(_heartbeat_interval)
                    try:
                        q.put_nowait(": keep-alive\n\n")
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

# ---------- WebSocket: anomaly event stream ----------
@app.websocket("/stream/ws")
async def stream_ws(ws: WebSocket):
    await ws.accept()
    _ws_subscribers.add(ws)
    try:
        while True:
            try:
                await ws.receive_text()
            except WebSocketDisconnect:
                break
    finally:
        _ws_subscribers.discard(ws)

# ---------- SSE: explanation stream relay ----------
@app.post("/explain/stream")
async def explain_stream(req: ExplainStreamRequest):
    """
    SSE relay of MCP streaming completions.
    - Content-Type: text/event-stream
    - Body: { equipment_id, per_feature, score, threshold, recent? }
    """
    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
        "Content-Type": "text/event-stream",
    }

    # Template fallback: one-shot SSE
    if EXPLAIN_PROVIDER != "mcp":
        async def _oneshot():
            msg = template_explain(
                req.equipment_id, req.per_feature, req.score, req.threshold, req.recent
            )["message"]
            yield f"data: {json.dumps({'content': msg})}\n\n".encode("utf-8")
        return StreamingResponse(_oneshot(), headers=headers)

    # MCP relay: forward raw SSE chunks
    async def _relay():
        async for chunk in stream_explanation_sse(
            req.equipment_id, req.per_feature, req.score, req.threshold, req.recent
        ):
            if chunk:
                yield chunk

    return StreamingResponse(_relay(), headers=headers)

def _b64json_decode(s: str) -> dict:
    if not s: return {}
    # pad and decode
    pad = '=' * (-len(s) % 4)
    return json.loads(base64.urlsafe_b64decode(s + pad).decode("utf-8"))

@app.get("/explain/stream/get")
async def explain_stream_get(
    equipment_id: str,
    score: float,
    threshold: float,
    pf: str,
    rv: str | None = None
):
    headers = {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
        "Content-Type": "text/event-stream",
    }
    per_feature = _b64json_decode(pf)
    recent = _b64json_decode(rv) if rv else None

    if EXPLAIN_PROVIDER != "mcp":
        async def _oneshot():
            msg = template_explain(equipment_id, per_feature, score, threshold, recent)["message"]
            yield f"data: {json.dumps({'content': msg})}\n\n".encode("utf-8")
        return StreamingResponse(_oneshot(), headers=headers)

    async def _relay():
        async for chunk in stream_explanation_sse(equipment_id, per_feature, score, threshold, recent):
            if chunk: yield chunk
    return StreamingResponse(_relay(), headers=headers)