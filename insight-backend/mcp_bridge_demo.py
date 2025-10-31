# insight-backend/mcp_bridge_demo.py (example)
import aiohttp, json

MCP_URL = "http://localhost:8090/mcp"
LLM_URL = "http://localhost:8091/v1/chat/completions"  # llama.cpp runtime (host mapped)

async def mcp(method, params):
    async with aiohttp.ClientSession() as s:
        async with s.post(MCP_URL, json={"jsonrpc":"2.0","id":1,"method":method,"params":params},
                          headers={"Accept":"application/json, text/event-stream",
                                   "MCP-Protocol-Version":"2025-06-18"}) as r:
            return await r.json()

def mcp_to_openai_tools(mcp_tools):
    out = []
    for t in mcp_tools:
        out.append({
            "type":"function",
            "function":{
                "name": t["name"],
                "description": t.get("description") or t.get("title",""),
                "parameters": t["inputSchema"]
            }
        })
    return out

async def run():
    # discover
    init = await mcp("initialize", {"protocolVersion":"2025-06-18"})
    lst = await mcp("tools/list", {})
    tools = mcp_to_openai_tools(lst["result"]["tools"])

    # ask the model; it may return tool_calls
    payload = {
        "model": "/models/Qwen3-8B-Q4_K_M.gguf",
        "messages": [{"role":"user","content":"List sensors and get recent readings for sensor 1."}],
        "tools": tools,
        "tool_choice": "auto"
    }
    async with aiohttp.ClientSession() as s:
        async with s.post(LLM_URL, json=payload) as r:
            first = await r.json()

    # handle tool_calls (if any), map to MCP tools/call, then continue the chat...
    print(json.dumps(first, indent=2))

# asyncio.run(run())
