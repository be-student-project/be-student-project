from __future__ import annotations

import asyncio
import json
import base64
import time
import logging
from contextlib import asynccontextmanager
from typing import List, Dict, Optional, AsyncIterator

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, Response
from pydantic import BaseModel, Field
from prometheus_client import Counter, Gauge, Histogram, CONTENT_TYPE_LATEST, generate_latest

from config import FEATURES, EXPLAIN_PROVIDER
from inference.engine import AnomalyEngine
from explanation.mcp_client import generate_explanation_async, stream_explanation_sse
from opcua_client.streamer import Streamer
from explanation.advisor import AnomalyAdvisor
from optimization.runner_loop import OptimizationRunner
from anomalies import store as anomaly_store
from api import anomalies as anomalies_api

logger = logging.getLogger("insight.api")

ENGINE = AnomalyEngine()
STREAMER = Streamer(ENGINE)
ADVISOR = AnomalyAdvisor()
OPTIMIZER = OptimizationRunner(engine=ENGINE)

EXPLAIN_COUNTER = Counter("explanations_total", "Explanation requests", ["provider", "status"])
EXPLAIN_LATENCY = Histogram("explain_latency_seconds", "Latency of /explain")
SSE_SUBSCRIBERS = Gauge("sse_subscribers", "Active SSE subscribers")
WS_SUBSCRIBERS = Gauge("ws_subscribers", "Active WebSocket subscribers")

_sse_subscribers: set[asyncio.Queue[str]] = set()
_ws_subscribers: set[WebSocket] = set()
_heartbeat_interval = 15.0


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """
    Application lifespan: initialize DB schema, subscribe streamer/advisor,
    start background tasks, and shut them down cleanly.
    """
    STREAMER.subscribe(_broadcast_event)
    STREAMER.subscribe(anomaly_store.handle_event)
    STREAMER.subscribe(ADVISOR.handle_event)

    anomaly_store.init_schema()

    try:
        await ADVISOR.start()
    except Exception as exc:
        logger.exception("Advisor failed to start; continuing without write-back: %s", exc)

    try:
        await STREAMER.start()
    except Exception as exc:
        logger.exception("OPC UA streamer failed to start; continuing without streaming: %s", exc)

    try:
        yield
    finally:
        try:
            await STREAMER.stop()
        except Exception:
            logger.exception("Failed to stop OPC UA streamer cleanly")

        try:
            await ADVISOR.stop()
        except Exception:
            logger.exception("Failed to stop advisor cleanly")


app = FastAPI(
    title="Insight Backend",
    version="0.2.2",
    description="Live anomaly streaming (SSE/WS) + LLM explanations (MCP)",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


app.include_router(anomalies_api.router)


class DetectRequest(BaseModel):
    """
    Batch anomaly scoring request.
    """
    equipment_id: str = Field(..., examples=["Equipment_1"])
    features: List[str] = Field(default=FEATURES, description="Feature order used in samples")
    samples: List[Dict[str, float]] = Field(..., description="List of {feature:value} dicts (time-ordered)")


class DetectResponse(BaseModel):
    """
    Batch anomaly scoring response.
    """
    equipment_id: str
    anomaly: bool
    score: float
    threshold: float
    per_feature: Dict[str, float]
    seq_len: int


class ExplainRequest(BaseModel):
    """
    Non-streaming explanation request.
    """
    equipment_id: str
    per_feature: Dict[str, float]
    score: float
    threshold: float
    recent: Optional[Dict[str, float]] = None


class ExplainStreamRequest(ExplainRequest):
    """
    Identical to ExplainRequest, used by the streaming endpoint.
    """
    pass


@app.on_event("startup")
async def _startup() -> None:
    """
    Start OPC UA streamer, anomaly advisor, optimization runner, and subscribe local pub/sub.
    """
    print("=== STARTUP: _startup() called ===", flush=True)
    STREAMER.subscribe(_broadcast_event)
    STREAMER.subscribe(ADVISOR.handle_event)

    print("=== STARTUP: Starting advisor ===", flush=True)
    try:
        await ADVISOR.start()
        print("=== STARTUP: Advisor started ===", flush=True)
    except Exception as exc:
        logger.exception("Advisor failed to start; continuing without write-back: %s", exc)
        print(f"=== STARTUP: Advisor exception: {exc} ===", flush=True)

    print("=== STARTUP: Starting optimizer ===", flush=True)
    logger.info("Starting optimization runner...")
    try:
        await OPTIMIZER.start()
        print("=== STARTUP: Optimizer started ===", flush=True)
        logger.info("Optimization runner start() call completed")
    except Exception as exc:
        logger.exception("Optimization runner failed to start; continuing without optimization: %s", exc)
        print(f"=== STARTUP: Optimizer exception: {exc} ===", flush=True)

    print("=== STARTUP: Starting streamer ===", flush=True)
    try:
        await STREAMER.start()
        print("=== STARTUP: Streamer started ===", flush=True)
    except Exception as exc:
        logger.exception("OPC UA streamer failed to start; continuing without streaming: %s", exc)
        print(f"=== STARTUP: Streamer exception: {exc} ===", flush=True)
    
    print("=== STARTUP: _startup() complete ===", flush=True)


@app.on_event("shutdown")
async def _shutdown() -> None:
    """
    Stop OPC UA streamer, anomaly advisor, and optimization runner on shutdown.
    """
    await STREAMER.stop()
    await ADVISOR.stop()
    await OPTIMIZER.stop()


_sse_subscribers: set[asyncio.Queue[str]] = set()
_ws_subscribers: set[WebSocket] = set()
_heartbeat_interval = 15.0


async def _broadcast_event(ev: dict) -> None:
    """
    Broadcast an anomaly event to all SSE and WebSocket subscribers.
    """
    if ev.get("type") != "score":
        return

    payload = json.dumps(ev, separators=(",", ":"))
    sse_chunk = f"data: {payload}\n\n"

    for q in list(_sse_subscribers):
        try:
            q.put_nowait(sse_chunk)
        except Exception:
            _sse_subscribers.discard(q)
            SSE_SUBSCRIBERS.set(len(_sse_subscribers))

    dead: List[WebSocket] = []
    for ws in list(_ws_subscribers):
        try:
            await ws.send_text(payload)
        except Exception:
            dead.append(ws)
    for ws in dead:
        _ws_subscribers.discard(ws)
        WS_SUBSCRIBERS.set(len(_ws_subscribers))


@app.get("/status")
def status() -> Dict[str, object]:
    """
    Service status and model metadata.
    """
    return {
        "ok": True,
        "features": ENGINE.features,
        "seq_len": ENGINE.seq_len,
        "threshold": ENGINE.threshold,
        "explain_provider": EXPLAIN_PROVIDER,
    }


@app.get("/optimization/status")
def optimization_status() -> Dict[str, object]:
    """
    Optimization runner status and metrics.
    """
    return OPTIMIZER.get_status()


@app.get("/metrics")
def metrics() -> Response:
    """
    Prometheus metrics exposition endpoint.
    """
    return Response(
        content=generate_latest(),
        media_type=CONTENT_TYPE_LATEST,
    )


@app.post("/detect", response_model=DetectResponse)
def detect(req: DetectRequest) -> DetectResponse:
    """
    Score a batch of samples for anomalies.
    """
    assert req.features == ENGINE.features, "Feature order mismatch"
    result = ENGINE.score_batch(req.samples)
    return DetectResponse(
        equipment_id=req.equipment_id,
        anomaly=result["anomaly"],
        score=result["score"],
        threshold=result["threshold"],
        per_feature=result["per_feature"],
        seq_len=result["seq_len"],
    )


@app.post("/explain")
async def explain_endpoint(req: ExplainRequest) -> Dict[str, object]:
    """
    Generate a non-streaming explanation via MCP. The endpoint always
    returns HTTP 200 with either a message or an error field.
    """
    t0 = time.perf_counter()
    try:
        if EXPLAIN_PROVIDER != "mcp":
            msg = "EXPLAIN_PROVIDER must be 'mcp' for explanations"
            EXPLAIN_COUNTER.labels(EXPLAIN_PROVIDER, "error").inc()
            return {
                "equipment_id": req.equipment_id,
                "message": msg,
                "error": "misconfigured_provider",
            }

        txt = await generate_explanation_async(
            req.equipment_id,
            req.per_feature,
            req.score,
            req.threshold,
            req.recent,
        )
        EXPLAIN_COUNTER.labels("mcp", "ok").inc()
        return {
            "equipment_id": req.equipment_id,
            "message": txt,
        }
    except Exception as e:
        logger.exception("Explain failed")
        EXPLAIN_COUNTER.labels("mcp", "error").inc()
        return {
            "equipment_id": req.equipment_id,
            "message": "explain failed",
            "error": str(e),
        }
    finally:
        EXPLAIN_LATENCY.observe(time.perf_counter() - t0)


@app.get("/stream/sse")
async def stream_sse() -> StreamingResponse:
    """
    Server-Sent Events stream of anomaly notifications with periodic
    heartbeats for connected clients.
    """
    q: asyncio.Queue[str] = asyncio.Queue(maxsize=100)
    _sse_subscribers.add(q)
    SSE_SUBSCRIBERS.set(len(_sse_subscribers))

    async def event_gen() -> AsyncIterator[str]:
        hb_task: Optional[asyncio.Task] = None
        try:
            yield "event: hello\ndata: {\"ok\":true}\n\n"

            async def heartbeat() -> None:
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
            SSE_SUBSCRIBERS.set(len(_sse_subscribers))
            if hb_task:
                hb_task.cancel()

    headers = {
        "Cache-Control": "no-cache, no-transform",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
        "Content-Type": "text/event-stream",
    }
    return StreamingResponse(event_gen(), headers=headers)


@app.websocket("/stream/ws")
async def stream_ws(ws: WebSocket) -> None:
    """
    WebSocket stream for anomaly notifications.
    """
    await ws.accept()
    _ws_subscribers.add(ws)
    WS_SUBSCRIBERS.set(len(_ws_subscribers))
    try:
        while True:
            try:
                await ws.receive_text()
            except WebSocketDisconnect:
                break
    finally:
        _ws_subscribers.discard(ws)
        WS_SUBSCRIBERS.set(len(_ws_subscribers))


@app.post("/explain/stream")
async def explain_stream(req: ExplainStreamRequest) -> StreamingResponse:
    """
    SSE relay for explanations. For MCP, streams the underlying LLM tokens.
    """
    headers = {
        "Cache-Control": "no-cache, no-transform",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
        "Content-Type": "text/event-stream",
    }

    if EXPLAIN_PROVIDER != "mcp":
        async def _oneshot_err() -> AsyncIterator[bytes]:
            yield b"event: error\n"
            yield b"data: {\"error\":\"EXPLAIN_PROVIDER must be 'mcp'\"}\n\n"

        return StreamingResponse(_oneshot_err(), headers=headers)

    async def _relay() -> AsyncIterator[bytes]:
        async for chunk in stream_explanation_sse(
            req.equipment_id,
            req.per_feature,
            req.score,
            req.threshold,
            req.recent,
        ):
            if chunk:
                yield chunk

    return StreamingResponse(_relay(), headers=headers)


def _b64json_decode(s: str) -> dict:
    """
    URL-safe base64 decode into a dict.
    """
    if not s:
        return {}
    pad = "=" * (-len(s) % 4)
    return json.loads(
        base64.urlsafe_b64decode(s + pad).decode("utf-8"),
    )


@app.get("/explain/stream/get")
async def explain_stream_get(
    equipment_id: str,
    score: float,
    threshold: float,
    pf: str,
    rv: str | None = None,
) -> StreamingResponse:
    """
    GET variant for SSE explanation relay using base64-encoded payload parts.
    """
    headers = {
        "Cache-Control": "no-cache, no-transform",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
        "Content-Type": "text/event-stream",
    }
    per_feature = _b64json_decode(pf)
    recent = _b64json_decode(rv) if rv else None

    if EXPLAIN_PROVIDER != "mcp":
        async def _oneshot_err() -> AsyncIterator[bytes]:
            yield b"event: error\n"
            yield b"data: {\"error\":\"EXPLAIN_PROVIDER must be 'mcp'\"}\n\n"

        return StreamingResponse(_oneshot_err(), headers=headers)

    async def _relay() -> AsyncIterator[bytes]:
        async for chunk in stream_explanation_sse(
            equipment_id,
            per_feature,
            score,
            threshold,
            recent,
        ):
            if chunk:
                yield chunk

    return StreamingResponse(_relay(), headers=headers)
