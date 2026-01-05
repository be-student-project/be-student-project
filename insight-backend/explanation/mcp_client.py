from __future__ import annotations

import json
from typing import Any, AsyncIterator, Dict, List, Optional

import httpx
from httpx import ConnectTimeout, HTTPStatusError, ReadTimeout, RequestError

from config import MCP_BASE_URL
from .sanitize import sanitize_text


_MCP_VERSION = "2025-06-18"
_EXPLAIN_TOOL = "explain_anomaly"


async def _rpc(method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Invoke an MCP JSON-RPC method against the configured server.

    The request always targets POST /mcp with the MCP-Protocol-Version header.
    A JSON-RPC response envelope is returned as a dict; HTTP and protocol errors
    are surfaced as exceptions with concise messages.
    """
    url = f"{MCP_BASE_URL.rstrip('/')}/mcp"
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "MCP-Protocol-Version": _MCP_VERSION,
    }
    body = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params:
        body["params"] = params

    timeout = httpx.Timeout(connect=10.0, read=300.0, write=20.0, pool=30.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        res = await client.post(url, headers=headers, json=body)
        res.raise_for_status()
        return res.json()


def _text_from_result(result: Dict[str, Any]) -> str:
    """
    Extract a readable text from an MCP tools/call result.

    Prefers text entries inside the 'content' list. If a 'structuredContent'
    object exists, it is appended in compact JSON for traceability.
    """
    parts: List[str] = []
    for c in result.get("content", []) or []:
        if isinstance(c, dict) and c.get("type") == "text":
            t = c.get("text", "")
            if t:
                parts.append(t)
        elif isinstance(c, str) and c:
            parts.append(c)
    sc = result.get("structuredContent")
    if sc is not None:
        try:
            parts.append("[structured] " + json.dumps(sc, separators=(",", ":")))
        except Exception:
            parts.append("[structured] " + str(sc))
    text = "\n".join(p for p in parts if p).strip()
    return text or "OK"


async def _ensure_initialized() -> None:
    """
    Initialize the MCP session to advertise capabilities and negotiate version.
    """
    await _rpc("initialize", {"protocolVersion": _MCP_VERSION})


async def list_tools() -> List[Dict[str, Any]]:
    """
    Return the server's tool metadata via tools/list.
    """
    await _ensure_initialized()
    rsp = await _rpc("tools/list", {})
    return rsp.get("result", {}).get("tools", []) or []


async def call_tool(name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """
    Call a specific MCP tool by name and return the 'result' map.

    The returned dict contains 'content' and may include 'structuredContent'
    and 'isError'. Errors are not raised; they are reflected by 'isError'.
    """
    await _ensure_initialized()
    rsp = await _rpc("tools/call", {"name": name, "arguments": arguments})
    return rsp.get("result", {}) or {}


async def generate_explanation_async(
    equipment_id: str,
    per_feature: Dict[str, float],
    score: float,
    threshold: float,
    recent: Optional[Dict[str, float]] = None,
    severity: Optional[Any] = None,
) -> str:
    """
    Generate a concise human-readable anomaly explanation via the MCP tool.

    This function performs a single non-streaming tools/call invocation against
    the 'explain_anomaly' tool and returns sanitized text. The tool is expected
    to accept a JSON payload with fields:
      • equipment_id: str
      • score: float
      • threshold: float
      • per_feature: map[str, float]
      • recent: optional map[str, float]
      • severity: optional any (int, str, or float)
    """
    try:
        payload = {
            "equipment_id": equipment_id,
            "score": float(score),
            "threshold": float(threshold),
            "per_feature": per_feature,
            "recent": recent or {},
            "severity": severity,
        }
        result = await call_tool(_EXPLAIN_TOOL, payload)
        text = _text_from_result(result)
        return sanitize_text(text)
    except (ConnectTimeout, ReadTimeout) as e:
        raise RuntimeError(f"MCP timeout: {e.__class__.__name__}") from e
    except HTTPStatusError as e:
        body = (e.response.text or "")[:1000]
        raise RuntimeError(f"MCP HTTP {e.response.status_code}: {body}") from e
    except RequestError as e:
        raise RuntimeError(f"MCP request error: {e}") from e
    except Exception as e:
        raise RuntimeError(f"MCP unexpected error: {e}") from e


async def stream_explanation_sse(
    equipment_id: str,
    per_feature: Dict[str, float],
    score: float,
    threshold: float,
    recent: Optional[Dict[str, float]] = None,
    severity: Optional[Any] = None,
) -> AsyncIterator[bytes]:
    """
    Produce a minimal SSE stream for API compatibility.

    The explanation tool call is non-streaming; this function emits a single
    'message' event with the final text payload.
    """
    text = await generate_explanation_async(equipment_id, per_feature, score, threshold, recent, severity)
    yield b"event: message\n"
    yield f"data: {json.dumps({'text': text})}\n\n".encode("utf-8")
