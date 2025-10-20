import json
from typing import Dict, List, Any, Optional, AsyncIterator

import httpx
from httpx import HTTPStatusError, RequestError, ReadTimeout, ConnectTimeout

from config import MCP_BASE_URL, MCP_MODEL

_SYSTEM_PROMPT = """You are an industrial operations assistant. Be concise, specific, and safe.
Explain anomalies using plain language and propose 1-3 pragmatic checks or actions.
Never invent data that wasn't provided.
"""

def _build_messages(equipment_id: str, per_feature: Dict[str, float], score: float, threshold: float, recent: Optional[Dict[str, float]]) -> List[Dict[str, Any]]:
    user = {
        "role": "user",
        "content": (
            "Explain this anomaly for an operator:\n"
            f"- equipment: {equipment_id}\n"
            f"- score: {score:.6f}\n"
            f"- threshold: {threshold:.6f}\n"
            f"- per_feature_mse: {json.dumps(per_feature)}\n"
            f"- recent_values: {json.dumps(recent or {})}\n"
            "Return short advice with likely causes and concrete next steps."
        )
    }
    return [{"role": "system", "content": _SYSTEM_PROMPT}, user]

async def generate_explanation_async(
    equipment_id: str,
    per_feature: Dict[str, float],
    score: float,
    threshold: float,
    recent: Optional[Dict[str, float]] = None
) -> str:
    """Non-streaming convenience used by the anomaly poller."""
    url = f"{MCP_BASE_URL.rstrip('/')}/v1/chat/completions"
    payload = {
        "model": MCP_MODEL,
        "messages": _build_messages(equipment_id, per_feature, score, threshold, recent),
        "stream": False
    }
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, read=30.0, connect=10.0)) as client:
            r = await client.post(url, json=payload)
            r.raise_for_status()
            data = r.json()
            return data["choices"][0]["message"]["content"]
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
    recent: Optional[Dict[str, float]] = None
) -> AsyncIterator[bytes]:
    """
    SSE relay: open MCP streaming and pass its SSE bytes through unchanged.
    """
    url = f"{MCP_BASE_URL.rstrip('/')}/v1/chat/completions"
    payload = {
        "model": MCP_MODEL,
        "messages": _build_messages(equipment_id, per_feature, score, threshold, recent),
        "stream": True
    }
    async with httpx.AsyncClient(timeout=None) as client:
        async with client.stream("POST", url, json=payload) as resp:
            resp.raise_for_status()
            async for chunk in resp.aiter_raw():
                if chunk:
                    yield chunk
