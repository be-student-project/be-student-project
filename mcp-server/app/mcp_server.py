from fastapi import FastAPI, WebSocket
from typing import Dict, Any
from pydantic import BaseModel, Field

app = FastAPI()

# Simple tool schema example
class ReadFileArgs(BaseModel):
    path: str = Field(..., pattern=r"^[\w./-]{1,256}$")

def read_file_tool(args: ReadFileArgs) -> Dict[str, Any]:
    p = args.path
    with open(p, "r", encoding="utf-8") as f:
        return {"path": p, "content": f.read()[:200_000]}

TOOLS = {
    "read_file": {
        "schema": ReadFileArgs,
        "handler": read_file_tool,
        "description": "Read a small text file from allowed paths",
    }
}

@app.websocket("/mcp")
async def mcp_ws(ws: WebSocket):
    await ws.accept()
    try:
        while True:
            req = await ws.receive_json()
            # Minimal JSON‑RPC 2.0 style
            if req.get("method") == "tools/call":
                name = req["params"]["name"]
                tool = TOOLS[name]
                args = tool["schema"](**req["params"].get("arguments", {}))
                result = tool["handler"](args)
                await ws.send_json({"jsonrpc": "2.0", "id": req["id"], "result": result})
    except Exception:
        await ws.close()
