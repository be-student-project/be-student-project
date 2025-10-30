from __future__ import annotations
import json
from typing import Dict, List, Any, Optional, AsyncIterator

import httpx
from httpx import HTTPStatusError, RequestError, ReadTimeout, ConnectTimeout

from config import MCP_BASE_URL, MCP_MODEL
from .sanitize import sanitize_text

_SYSTEM_PROMPT = """You are an industrial operations assistant. Be concise, specific, and safe.
Explain anomalies using plain language and propose 1-3 pragmatic checks or actions.
Never invent data that wasn't provided.
"""

def _capability_block(openai_tools: List[Dict[str, Any]]) -> str:
    """
    Render a compact, model-visible tools summary inside the system prompt.
    This makes tools discoverable even if the active Jinja template doesn't
    inject the `tools` block.
    """
    if not openai_tools:
        return ""
    lines = ["\nTOOLS AVAILABLE (invoke only if helpful):"]
    for t in openai_tools:
        fn = t.get("function", {})
        name = fn.get("name", "")
        desc = fn.get("description", "")
        params = fn.get("parameters", {})
        # keep schema short
        schema_str = json.dumps(params, separators=(",", ":"))[:600]
        lines.append(f"- {name}: {desc} | parameters schema: {schema_str}")
    lines.append("If you must call a tool, the server may perform it for you and return the result.")
    return "\n".join(lines)

def _build_messages(
    equipment_id: str,
    per_feature: Dict[str, float],
    score: float,
    threshold: float,
    recent: Optional[Dict[str, float]],
    openai_tools: Optional[List[Dict[str, Any]]] = None
) -> List[Dict[str, Any]]:
    sys = _SYSTEM_PROMPT + _capability_block(openai_tools or [])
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
    return [{"role": "system", "content": sys}, user]

# ---------- MCP <-> tools bridge ----------

async def _mcp(method: str, params: Dict[str, Any]) -> Dict[str, Any]:
    url = f"{MCP_BASE_URL.rstrip('/')}/mcp"
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "MCP-Protocol-Version": "2025-06-18",
    }
    tcfg = httpx.Timeout(connect=5.0, read=30.0, write=15.0, pool=30.0)
    async with httpx.AsyncClient(timeout=tcfg) as client:
        r = await client.post(url, headers=headers, json={
            "jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}
        })
        r.raise_for_status()
        return r.json()

async def _discover_tools_openai() -> List[Dict[str, Any]]:
    await _mcp("initialize", {"protocolVersion": "2025-06-18"})
    res = await _mcp("tools/list", {})
    tools = res.get("result", {}).get("tools", []) or []
    # Map to OpenAI-style tool schema
    out = []
    for t in tools:
        out.append({
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t.get("description") or t.get("title", ""),
                "parameters": t.get("inputSchema", {"type": "object", "properties": {}})
            }
        })
    return out

async def _call_mcp_tool(name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    res = await _mcp("tools/call", {"name": name, "arguments": arguments})
    result = res.get("result", {}) or {}
    content = result.get("content") or []
    text_parts = []
    for c in content:
        if isinstance(c, dict) and c.get("type") == "text":
            text_parts.append(c.get("text", ""))
    sc = result.get("structuredContent")
    if sc is not None:
        text_parts.append(f"[structured]: {json.dumps(sc, separators=(',',':'))}")
    text = "\n".join([t for t in text_parts if t]).strip() or "OK"
    return {"text": text, "raw": result}

# ---------- Non-streaming completions with auto tools ----------

async def generate_explanation_async(
    equipment_id: str,
    per_feature: Dict[str, float],
    score: float,
    threshold: float,
    recent: Optional[Dict[str, float]] = None
) -> str:
    """
    Calls MCP tools-aware LLM (auto). Executes at most one tool-call round,
    then returns a sanitized final message.
    """
    url = f"{MCP_BASE_URL.rstrip('/')}/v1/chat/completions"
    tools = await _discover_tools_openai()
    base_messages = _build_messages(equipment_id, per_feature, score, threshold, recent, tools)

    try:
        payload = {
            "model": MCP_MODEL,
            "messages": base_messages,
            "tools": tools,          # allowed because --jinja is set on runtime
            "tool_choice": "auto",
            "stream": False,
        }

        timeout = httpx.Timeout(connect=10.0, read=90.0, write=30.0, pool=90.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.post(url, json=payload)
            r.raise_for_status()
            data = r.json()

        choices = data.get("choices", [])
        final_messages = base_messages[:]
        if choices and isinstance(choices[0], dict):
            msg = choices[0].get("message") or {}
            tool_calls = msg.get("tool_calls") or []
            if tool_calls:
                # append assistant msg first (so the model "remembers" the decision)
                final_messages.append(msg)
                for tc in tool_calls:
                    name = (tc.get("function") or {}).get("name")
                    args_json = (tc.get("function") or {}).get("arguments", "{}")
                    try:
                        args = json.loads(args_json) if isinstance(args_json, str) else (args_json or {})
                    except Exception:
                        args = {}
                    result = await _call_mcp_tool(name, args)
                    final_messages.append({
                        "role": "tool",
                        "tool_call_id": tc.get("id") or "",
                        "name": name,
                        "content": result["text"],
                    })
                # ask for final answer with no further tools
                final_payload = {
                    "model": MCP_MODEL,
                    "messages": final_messages,
                    "tool_choice": "none",
                    "stream": False,
                }
                async with httpx.AsyncClient(timeout=timeout) as client:
                    r2 = await client.post(url, json=final_payload)
                    r2.raise_for_status()
                    data = r2.json()
            else:
                # no tool calls – we already have a final assistant message
                data = {"choices": [ {"message": msg} ]}

        choices = data.get("choices", [])
        if choices:
            msg = choices[0].get("message")
            if msg and isinstance(msg, dict) and "content" in msg:
                return sanitize_text(msg["content"])
            if "text" in choices[0]:
                return sanitize_text(choices[0]["text"])

        s = json.dumps(data)[:1000]
        raise RuntimeError(f"Unexpected MCP response shape: {s}")

    except (ConnectTimeout, ReadTimeout) as e:
        raise RuntimeError(f"MCP timeout: {e.__class__.__name__}") from e
    except HTTPStatusError as e:
        body = (e.response.text or "")[:1000]
        raise RuntimeError(f"MCP HTTP {e.response.status_code}: {body}") from e
    except RequestError as e:
        raise RuntimeError(f"MCP request error: {e}") from e
    except Exception as e:
        raise RuntimeError(f"MCP unexpected error: {e}") from e

# ---------- Streaming relay (two-pass: probe → stream) ----------

async def stream_explanation_sse(
    equipment_id: str,
    per_feature: Dict[str, float],
    score: float,
    threshold: float,
    recent: Optional[Dict[str, float]] = None
) -> AsyncIterator[bytes]:
    """
    Two-pass streaming:
      1) Non-stream probe with tools='auto' to see if tool_calls are requested; execute them.
      2) Stream the *final* pass with tool_choice='none' and WITHOUT `tools` (avoids tools+stream issues).
    """
    url = f"{MCP_BASE_URL.rstrip('/')}/v1/chat/completions"
    tools = await _discover_tools_openai()
    base_messages = _build_messages(equipment_id, per_feature, score, threshold, recent, tools)

    # ----- Pass 1: probe (non-stream) -----
    timeout = httpx.Timeout(connect=10.0, read=90.0, write=30.0, pool=90.0)
    probe_payload = {
        "model": MCP_MODEL,
        "messages": base_messages,
        "tools": tools,
        "tool_choice": "auto",
        "stream": False
    }

    messages_for_stream = base_messages
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.post(url, json=probe_payload)
            r.raise_for_status()
            data = r.json()

        choices = data.get("choices", [])
        if choices and isinstance(choices[0], dict):
            msg = choices[0].get("message") or {}
            tool_calls = msg.get("tool_calls") or []
            if tool_calls:
                follow = base_messages[:] + [msg]
                for tc in tool_calls:
                    name = (tc.get("function") or {}).get("name")
                    args_json = (tc.get("function") or {}).get("arguments", "{}")
                    try:
                        args = json.loads(args_json) if isinstance(args_json, str) else (args_json or {})
                    except Exception:
                        args = {}
                    result = await _call_mcp_tool(name, args)
                    follow.append({
                        "role": "tool",
                        "tool_call_id": tc.get("id") or "",
                        "name": name,
                        "content": result["text"],
                    })
                messages_for_stream = follow
            else:
                # no tool call – stream a fresh final answer from the same base prompt
                messages_for_stream = base_messages
    except Exception:
        # On any probe failure, fall back to just streaming from base
        messages_for_stream = base_messages

    # ----- Pass 2: final (stream) with no tools -----
    stream_payload = {
        "model": MCP_MODEL,
        "messages": messages_for_stream,
        "tool_choice": "none",
        "stream": True
        # IMPORTANT: omit "tools" here to avoid server/template conflicts
    }
    async with httpx.AsyncClient(timeout=None) as client:
        async with client.stream("POST", url, json=stream_payload) as resp:
            resp.raise_for_status()
            async for chunk in resp.aiter_raw():
                if chunk:
                    yield chunk
