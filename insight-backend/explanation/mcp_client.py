import asyncio
import json
from typing import Dict, List, Any, Optional

import httpx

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

async def generate_explanation_async(equipment_id: str, per_feature: Dict[str, float], score: float, threshold: float, recent: Optional[Dict[str, float]] = None) -> str:
    """
    Calls your MCP gateway -> llama.cpp (/v1/chat/completions). Non-streaming for simplicity.
    """
    url = f"{MCP_BASE_URL.rstrip('/')}/v1/chat/completions"
    payload = {
        "model": MCP_MODEL,
        "messages": _build_messages(equipment_id, per_feature, score, threshold, recent),
        "stream": False
    }

    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(url, json=payload)
        r.raise_for_status()
        data = r.json()
        # OpenAI-compatible: choices[0].message.content
        try:
            return data["choices"][0]["message"]["content"]
        except Exception:
            return f"Explanation unavailable (unexpected response): {data}"
