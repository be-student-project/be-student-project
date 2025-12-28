from __future__ import annotations

import asyncio
import json
import base64
import time
import logging
from contextlib import asynccontextmanager
from typing import List, Dict, Optional, AsyncIterator, Union

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, Response
from pydantic import BaseModel, Field
from prometheus_client import Counter, Gauge, Histogram, CONTENT_TYPE_LATEST, generate_latest

from config import FEATURES, EXPLAIN_PROVIDER
from inference.engine import AnomalyEngine
from explanation.mcp_client import generate_explanation_async, stream_explanation_sse
from opcua_client.streamer import Streamer
from explanation.advisor import AnomalyAdvisor, calculate_anomaly_severity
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
    Application lifespan: initialize DB schema, subscribe streamer/advisor/optimizer,
    start background tasks, and shut them down cleanly.
    """
    STREAMER.subscribe(_broadcast_event)
    STREAMER.subscribe(anomaly_store.handle_event)
    STREAMER.subscribe(ADVISOR.handle_event)

    anomaly_store.init_schema()

    # print("=== LIFESPAN: Starting advisor... ===", flush=True)
    logger.info("Starting advisor...")
    try:
        await ADVISOR.start()
        # print("=== LIFESPAN: Advisor.start() returned successfully ===", flush=True)
        logger.info("Advisor started successfully")
    except Exception as exc:
        # print(f"=== LIFESPAN: Advisor.start() raised exception: {exc} ===", flush=True)
        logger.exception("Advisor failed to start; continuing without write-back: %s", exc)

    logger.info("Starting optimization runner...")
    try:
        await OPTIMIZER.start()
        logger.info("Optimization runner started successfully")
    except Exception as exc:
        logger.exception("Optimization runner failed to start; continuing without optimization: %s", exc)

    logger.info("Starting OPC UA streamer...")
    try:
        await STREAMER.start()
        logger.info("OPC UA streamer started successfully")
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
            await OPTIMIZER.stop()
        except Exception:
            logger.exception("Failed to stop optimization runner cleanly")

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
    severity: Optional[Union[int, str]] = None


class ExplainStreamRequest(ExplainRequest):
    """
    Identical to ExplainRequest, used by the streaming endpoint.
    """
    pass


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


@app.get("/optimization/capabilities")
async def optimization_capabilities() -> Dict[str, object]:
    """
    Discover and return optimizable parameters from OPC UA server.
    
    Returns writable parameters with metadata including data types,
    current values, and inferred safety limits. Results are cached
    for 5 minutes to avoid repeated OPC UA browsing.
    """
    from optimization.backend import OpcuaEpisodeBackend
    from optimization.capabilities import get_cache
    from config import OPCUA_ENDPOINT, OPCUA_NS_INDEX
    
    cache = get_cache()
    
    # Try to return cached data first
    cached_capabilities = cache.get_capabilities()
    cached_limits = cache.get_safety_limits()
    
    if cached_capabilities is not None and cached_limits is not None:
        return {
            "success": True,
            "cached": True,
            "equipment_id": "Machine1",
            "parameters": cached_capabilities,
            "safety_limits": cached_limits,
            "timestamp": time.time()
        }
    
    # Cache miss or expired - perform discovery
    try:
        backend = OpcuaEpisodeBackend(
            equipment_id="Machine1",
            endpoint=OPCUA_ENDPOINT,
            ns_index=OPCUA_NS_INDEX
        )
        
        # Connect and discover
        backend.connect(wait_for_available=False)
        
        discovered_params = backend.discover_writable_parameters()
        
        if not discovered_params:
            logger.warning("No writable parameters discovered")
            return {
                "success": False,
                "error": "No writable parameters found",
                "equipment_id": "Machine1",
                "parameters": {},
                "safety_limits": {},
                "timestamp": time.time()
            }
        
        # Infer safety limits
        safety_limits = backend.infer_safety_limits_from_discovered(discovered_params)
        
        # Build tag group map for compatibility
        tag_group_map = {
            name: (meta["group"], meta["data_type"])
            for name, meta in discovered_params.items()
        }
        
        # Update cache
        cache.update(discovered_params, safety_limits, tag_group_map)
        
        # Disconnect
        backend.disconnect()
        
        return {
            "success": True,
            "cached": False,
            "equipment_id": "Machine1",
            "parameters": discovered_params,
            "safety_limits": safety_limits,
            "timestamp": time.time()
        }
        
    except Exception as e:
        logger.exception("Failed to discover optimization capabilities")
        return {
            "success": False,
            "error": str(e),
            "equipment_id": "Machine1",
            "parameters": {},
            "safety_limits": {},
            "timestamp": time.time()
        }


@app.get("/optimization/status")
def optimization_status() -> Dict[str, object]:
    """
    Optimization runner status and metrics.
    """
    return OPTIMIZER.get_status()


@app.post("/optimization/setpoint")
async def optimization_setpoint(request: Request) -> Dict[str, object]:
    """
    Set a parameter value via OPC UA.
    
    Expects JSON: {"equipment_id": str, "parameter": str, "value": float}
    """
    try:
        data = await request.json()
        equipment_id = data.get("equipment_id", "Machine1")
        parameter = data.get("parameter")
        value = data.get("value")
        
        if not parameter or value is None:
            return {"success": False, "error": "Missing parameter or value"}
        
        # Use the optimizer's backend to set the value
        from optimization.backend import OpcuaEpisodeBackend
        from config import OPCUA_ENDPOINT, OPCUA_NS_INDEX
        
        backend = OpcuaEpisodeBackend(
            equipment_id=equipment_id,
            endpoint=OPCUA_ENDPOINT,
            ns_index=OPCUA_NS_INDEX
        )
        
        backend.connect(wait_for_available=False)
        
        # Set the parameter value
        success = backend.set_parameter_value(parameter, float(value))
        
        backend.disconnect()
        
        if success:
            logger.info(f"Set {parameter} = {value} for {equipment_id}")
            return {"success": True, "parameter": parameter, "value": value}
        else:
            return {"success": False, "error": f"Failed to set {parameter}"}
            
    except Exception as e:
        logger.exception("Failed to set setpoint")
        return {"success": False, "error": str(e)}


@app.get("/optimization/tags")
async def optimization_tags() -> Dict[str, object]:
    """
    Read OPC UA Optimizer tags from the optimization runner's cached nodes.
    Returns suggestion data from Machine1/Optimizer folder.
    """
    try:
        # Get cached node references from optimizer runner
        if not OPTIMIZER._ready or "Machine1" not in OPTIMIZER._advisor_nodes:
            return {
                "available": False,
                "targetTag": "",
                "targetId": 0,
                "suggestedValue": 0.0,
                "suggestionMessage": "Optimizer not ready",
                "confidence": 0.0,
                "severity": "none",
                "episodeCount": 0,
                "bestReward": 0.0,
                "timestamp": time.time()
            }
        
        nodes = OPTIMIZER._advisor_nodes["Machine1"]
        
        # Read values from cached node references with connection error handling
        def read_values():
            try:
                return {
                    "available": nodes["available"].get_value(),
                    "targetTag": nodes["target_tag"].get_value(),
                    "targetId": nodes["target_id"].get_value(),
                    "suggestedValue": nodes["value"].get_value(),
                    "suggestionMessage": nodes["message"].get_value(),
                    "confidence": nodes["confidence"].get_value(),
                    "severity": nodes["severity"].get_value(),
                    "episodeCount": nodes["episode_count"].get_value(),
                    "bestReward": nodes["best_reward"].get_value(),
                    "timestamp": time.time()
                }
            except (BrokenPipeError, ConnectionError, OSError) as e:
                # Connection lost - log and raise to outer handler
                logger.warning(f"OPC UA connection lost while reading tags: {e}")
                raise
        
        data = await asyncio.to_thread(read_values)
        return data
    
    except (BrokenPipeError, ConnectionError, OSError):
        # Return graceful response when connection is lost (optimizer will reconnect)
        logger.warning("OPC UA connection temporarily unavailable, returning default response")
        return {
            "available": False,
            "targetTag": "",
            "targetId": 0,
            "suggestedValue": 0.0,
            "suggestionMessage": "OPC UA connection temporarily unavailable - reconnecting...",
            "confidence": 0.0,
            "severity": "none",
            "episodeCount": 0,
            "bestReward": 0.0,
            "timestamp": time.time()
        }
    except Exception as e:
        logger.exception("Failed to read OPC UA Optimizer tags")
        return {
            "available": False,
            "targetTag": "",
            "targetId": 0,
            "suggestedValue": 0.0,
            "suggestionMessage": f"Error reading tags: {str(e)}",
            "confidence": 0.0,
            "severity": "none",
            "episodeCount": 0,
            "bestReward": 0.0,
            "timestamp": time.time()
        }


@app.post("/optimization/test/all")
async def optimization_test_all(request: Request) -> Dict[str, object]:
    """
    Test endpoint: Injects fake optimization suggestions for a specific parameter.
    Used for testing the optimization widget display.
    
    Expects JSON body: {"target_param": "ChuckSpeedRPM"}
    """
    import random
    
    # All 7 parameters with their IDs and typical value ranges (matching TAG_REGISTRY)
    PARAMETERS = {
        "ChuckSpeedRPM": {"id": 110, "base": 110, "range": 20},
        "DualMode": {"id": 70, "base": 1, "range": 1},  # Boolean-like
        "LayOn": {"id": 80, "base": 50, "range": 20},
        "TapeLength": {"id": 20, "base": 1000, "range": 200},
        "WaitOffset": {"id": 10, "base": 100, "range": 30},
        "OnRollPosition": {"id": 90, "base": 500, "range": 100},
        "PrepareTape": {"id": 60, "base": 2, "range": 1},
    }
    
    # Get target parameter from request body
    try:
        body = await request.json()
        target_param = body.get("target_param")
    except:
        target_param = None
    
    # Must specify a parameter
    if not target_param or target_param not in PARAMETERS:
        return {
            "success": False,
            "message": f"Invalid or missing target_param. Must be one of: {list(PARAMETERS.keys())}",
            "data": None
        }
    
    param_name = target_param
    param_info = PARAMETERS[param_name]
    
    # Generate random but realistic test data
    base_value = param_info["base"]
    value_range = param_info["range"]
    suggested_change = random.randint(-value_range, value_range)
    
    confidence = round(random.uniform(0.60, 0.90), 2)
    severities = ["low", "medium", "high"]
    severity = random.choice(severities)
    
    change_pct = abs(suggested_change / base_value * 100) if base_value != 0 else 0
    direction = "Increase" if suggested_change > 0 else "Decrease"
    
    test_suggestion = {
        "available": True,
        "targetTag": param_name,
        "targetId": param_info["id"],
        "suggestedValue": suggested_change,
        "suggestionMessage": f"[TEST] {direction} {param_name} by {change_pct:.1f}%",
        "confidence": confidence,
        "severity": severity,
        "episodeCount": 999,
        "bestReward": round(random.uniform(-20.0, -5.0), 3),
        "timestamp": time.time()
    }
    
    try:
        from opcua import ua
        
        # Write test data to OPC UA optimizer tags if connected
        if OPTIMIZER._ready and "Machine1" in OPTIMIZER._advisor_nodes:
            nodes = OPTIMIZER._advisor_nodes["Machine1"]
            
            def write_test_data():
                nodes["available"].set_value(ua.Variant(True, ua.VariantType.Boolean))
                nodes["target_tag"].set_value(ua.Variant(param_name, ua.VariantType.String))
                nodes["target_id"].set_value(ua.Variant(param_info["id"], ua.VariantType.Int32))
                nodes["value"].set_value(ua.Variant(float(suggested_change), ua.VariantType.Float))
                nodes["message"].set_value(ua.Variant(test_suggestion["suggestionMessage"], ua.VariantType.String))
                nodes["confidence"].set_value(ua.Variant(confidence, ua.VariantType.Float))
                nodes["severity"].set_value(ua.Variant(severity, ua.VariantType.String))
                nodes["episode_count"].set_value(ua.Variant(999, ua.VariantType.Int32))
                nodes["best_reward"].set_value(ua.Variant(test_suggestion["bestReward"], ua.VariantType.Float))
            
            await asyncio.to_thread(write_test_data)
            
            logger.info(f"[TEST] Injected {param_name} test suggestion: {suggested_change:+d} ({severity}) [ID: {param_info['id']}]")
            
            return {
                "success": True,
                "message": f"Test suggestion for {param_name} written to OPC UA",
                "data": test_suggestion
            }
        else:
            logger.warning("[TEST] Optimizer not connected to OPC UA, returning data only")
            return {
                "success": True,
                "message": f"Test suggestion for {param_name} generated (OPC UA not connected)",
                "data": test_suggestion
            }
            
    except Exception as e:
        logger.error(f"[TEST] Error writing test suggestion: {e}")
        return {
            "success": False,
            "message": str(e),
            "data": test_suggestion
        }


@app.post("/optimization/accept")
async def optimization_accept() -> Dict[str, object]:
    """
    Accept an optimization suggestion by writing AcceptCommand=true to OPC UA.
    The simulator will then apply the suggested value to the target tag.
    """
    try:
        from opcua import ua
        
        # Get cached node references from optimizer runner
        if not OPTIMIZER._ready or "Machine1" not in OPTIMIZER._advisor_nodes:
            return {
                "success": False,
                "message": "Optimizer not ready",
                "timestamp": time.time()
            }
        
        nodes = OPTIMIZER._advisor_nodes["Machine1"]
        accept_node = nodes["accept"]
        
        # Write true to AcceptCommand
        def write_accept():
            accept_node.set_value(ua.Variant(True, ua.VariantType.Boolean))
        
        await asyncio.to_thread(write_accept)
        
        logger.info("Optimization suggestion accepted via OPC UA")
        return {
            "success": True,
            "message": "Suggestion accepted",
            "timestamp": time.time()
        }
            
    except Exception as e:
        logger.exception("Failed to accept optimization suggestion")
        return {
            "success": False,
            "message": f"Error accepting suggestion: {str(e)}",
            "timestamp": time.time()
        }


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

        # Calculate severity if not provided
        severity = req.severity
        if severity is None:
            model_severity = calculate_anomaly_severity(req.score, req.threshold)
            # Map model severity (1-3) to explain tool severity strings
            severity_map = {1: "low", 2: "medium", 3: "high"}
            severity = severity_map.get(model_severity, "medium")

        txt = await generate_explanation_async(
            req.equipment_id,
            req.per_feature,
            req.score,
            req.threshold,
            req.recent,
            severity,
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


# ============================================================================
# Database Integration Endpoints
# ============================================================================

@app.get("/optimization/suggestions/pending")
def get_pending_suggestions_endpoint(equipment_id: str = "Machine1", limit: int = 10):
    """
    Get pending optimization suggestions from database.
    
    Returns suggestions that operators haven't accepted/rejected yet.
    """
    try:
        from optimization.database_integration import get_pending_suggestions
        suggestions = get_pending_suggestions(equipment_id, limit)
        return {"suggestions": suggestions, "count": len(suggestions)}
    except Exception as e:
        logger.error(f"Failed to fetch pending suggestions: {e}")
        return {"suggestions": [], "count": 0, "error": str(e)}


@app.post("/optimization/suggestions/{suggestion_id}/accept")
def accept_suggestion_endpoint(suggestion_id: int, comment: Optional[str] = None):
    """
    Mark a suggestion as accepted by operator.
    
    Args:
        suggestion_id: Database ID of suggestion
        comment: Optional operator comment
    """
    try:
        from optimization.database_integration import accept_suggestion
        accept_suggestion(suggestion_id, comment)
        return {"success": True, "suggestion_id": suggestion_id, "status": "accepted"}
    except Exception as e:
        logger.error(f"Failed to accept suggestion {suggestion_id}: {e}")
        return {"success": False, "error": str(e)}


@app.post("/optimization/suggestions/{suggestion_id}/reject")
def reject_suggestion_endpoint(suggestion_id: int, comment: Optional[str] = None):
    """
    Mark a suggestion as rejected by operator.
    
    Args:
        suggestion_id: Database ID of suggestion
        comment: Optional operator comment explaining why rejected
    """
    try:
        from database.connection import get_db_connection
        query = '''
            UPDATE optimization_suggestions
            SET status = 'rejected',
                operator_comment = %s,
                rejected_at = NOW()
            WHERE id = %s
        '''
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute(query, (comment, suggestion_id))
        conn.commit()
        cursor.close()
        conn.close()
        
        return {"success": True, "suggestion_id": suggestion_id, "status": "rejected"}
    except Exception as e:
        logger.error(f"Failed to reject suggestion {suggestion_id}: {e}")
        return {"success": False, "error": str(e)}


@app.get("/optimization/episodes/recent")
def get_recent_episodes(equipment_id: str = "Machine1", limit: int = 20):
    """
    Get recent optimization episodes from database.
    
    Returns episode history with rewards, metrics, and setpoints.
    """
    try:
        from database.connection import get_db_connection
        query = '''
            SELECT 
                episode_number,
                reward,
                throughput_per_min,
                avg_anomaly_score,
                setpoints,
                completed_at
            FROM optimization_episodes
            WHERE equipment_id = %s
            ORDER BY episode_number DESC
            LIMIT %s
        '''
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute(query, (equipment_id, limit))
        episodes = cursor.fetchall()
        cursor.close()
        conn.close()
        
        # Convert datetime to string
        for ep in episodes:
            if 'completed_at' in ep and ep['completed_at']:
                ep['completed_at'] = ep['completed_at'].isoformat()
            if 'setpoints' in ep and isinstance(ep['setpoints'], str):
                ep['setpoints'] = json.loads(ep['setpoints'])
        
        return {"episodes": episodes, "count": len(episodes)}
    except Exception as e:
        logger.error(f"Failed to fetch recent episodes: {e}")
        return {"episodes": [], "count": 0, "error": str(e)}


@app.get("/optimization/statistics")
def get_optimization_statistics(equipment_id: str = "Machine1", days_back: int = 7):
    """
    Get optimization performance statistics.
    
    Returns aggregated metrics like average reward, total episodes, best config, etc.
    """
    try:
        from database.connection import get_db_connection
        query = '''
            SELECT 
                COUNT(*) as total_episodes,
                AVG(reward) as avg_reward,
                MAX(reward) as best_reward,
                MIN(reward) as worst_reward,
                AVG(throughput_per_min) as avg_throughput,
                AVG(avg_anomaly_score) as avg_anomaly
            FROM optimization_episodes
            WHERE equipment_id = %s
              AND completed_at >= DATE_SUB(NOW(), INTERVAL %s DAY)
        '''
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute(query, (equipment_id, days_back))
        stats = cursor.fetchone()
        
        # Get best configuration
        query_best = '''
            SELECT setpoints, reward, throughput_per_min, avg_anomaly_score
            FROM optimization_episodes
            WHERE equipment_id = %s
            ORDER BY reward DESC
            LIMIT 1
        '''
        cursor.execute(query_best, (equipment_id,))
        best_config = cursor.fetchone()
        
        if best_config and 'setpoints' in best_config and isinstance(best_config['setpoints'], str):
            best_config['setpoints'] = json.loads(best_config['setpoints'])
        
        cursor.close()
        conn.close()
        
        return {
            "statistics": stats,
            "best_configuration": best_config,
            "period_days": days_back,
        }
    except Exception as e:
        logger.error(f"Failed to fetch optimization statistics: {e}")
        return {"error": str(e)}


@app.get("/database/test")
def test_database_connection():
    """Test database connection."""
    try:
        from database.connection import test_connection
        success = test_connection()
        return {"connected": success, "message": "✅ Database connection working!" if success else "❌ Connection failed"}
    except Exception as e:
        return {"connected": False, "error": str(e)}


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
