import os, sys, time, inspect
from typing import Any, Dict
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse, PlainTextResponse
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST

sys.path.append(os.path.dirname(__file__))
from providers.factory import build_provider
import database.database_manager as dbm

app = FastAPI()
PROVIDER = None

REQ_COUNTER = Counter("http_requests_total","HTTP requests",["path","method","code"])
LATENCY = Histogram("http_request_seconds","Request duration seconds",["path","method"])

@app.on_event("startup")
async def _startup():
    global PROVIDER
    PROVIDER = build_provider()

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/metrics")
def metrics():
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)

def _headers_sse() -> Dict[str, str]:
    return {
        "Cache-Control": "no-cache",
        "Connection": "keep-alive",
        "X-Accel-Buffering": "no",
    }


# get the database schema including tables, columns, and types to give context for the LLM to create its queries
def get_database_schema() -> dict:
    try:
        schema = dbm.fetch_db_schema_tables()
        return {
            "success": True,
            "schema": schema,
            "message": f"Retrieved schema for {len(schema)} columns"
        }
    except Exception as e:
        return {
            "success": False,
            "error": str(e),
            "message": "Failed to retrieve database schema"
        }


# send LLM query to database manager and return the result
def execute_select_query(query: str) -> dict:
    try:
        # extra security check: only allow SELECT queries.
        # gives further context to LLM
        query_stripped = query.strip().upper()
        if not query_stripped.startswith("SELECT"):
            return {
                "success": False,
                "error": "Only SELECT queries are allowed",
                "message": "Query must start with SELECT"
            }

        # additional extra security: block dangerous keywords
        dangerous_keywords = ["INSERT", "UPDATE", "DELETE", "DROP", "CREATE", "ALTER", "GRANT", "REVOKE"]
        if any(keyword in query_stripped for keyword in dangerous_keywords):
            return {
                "success": False,
                "error": "Query contains forbidden keywords",
                "message": "Only SELECT queries are allowed"
            }

        data = dbm.llm_select_query(query)
        return {
            "success": True,
            "data": data,
            "row_count": len(data),
            "message": f"Query executed successfully, returned {len(data)} rows"
        }
    except Exception as e:
        return {
            "success": False,
            "error": str(e),
            "message": "Failed to execute query"
        }


# define MCP tools in OpenAI function-calling format
MCP_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_database_schema",
            "description": "Get the complete database schema including all tables, columns, data types, and constraints. Use this to understand what data is available before writing queries.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "execute_select_query",
            "description": "Execute a SELECT query on the database. Only SELECT statements are allowed. Use get_database_schema first to understand the available tables and columns.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "The SQL SELECT query to execute. Must start with SELECT and only query existing tables."
                    }
                },
                "required": ["query"]
            }
        }
    }
]


def execute_mcp_tool(tool_name: str, arguments: dict) -> dict:
    if tool_name == "get_database_schema":
        return get_database_schema()
    elif tool_name == "execute_select_query":
        return execute_select_query(arguments.get("query", ""))
    else:
        return {
            "success": False,
            "error": f"Unknown tool: {tool_name}",
            "message": "Tool not found"
        }


@app.post("/v1/chat/completions")
async def chat_completions(req: Request):
    t0 = time.perf_counter()
    payload: Dict[str, Any] = await req.json()
    messages = payload.get("messages", [])
    tools = payload.get("tools")
    tool_choice = payload.get("tool_choice")
    stream = bool(payload.get("stream", True))
    extra = {k: v for k, v in payload.items()
             if k not in {"messages","tools","tool_choice","model","stream"}}

    try:
        obj = PROVIDER.chat(messages, tools=tools, tool_choice=tool_choice, stream=stream, **extra)

        if stream:
            if inspect.isasyncgen(obj) or hasattr(obj, "__aiter__"):
                async def stream_gen():
                    async for event in obj:
                        yield event
                return StreamingResponse(stream_gen(), media_type="text/event-stream", headers=_headers_sse())

            if inspect.iscoroutine(obj):
                res = await obj
                if inspect.isasyncgen(res) or hasattr(res, "__aiter__"):
                    async def stream_gen2():
                        async for event in res:
                            yield event
                    return StreamingResponse(stream_gen2(), media_type="text/event-stream", headers=_headers_sse())
                return JSONResponse(res)

            return JSONResponse(obj)

        if inspect.iscoroutine(obj):
            data = await obj
        elif inspect.isasyncgen(obj) or hasattr(obj, "__aiter__"):
            async def _collect():
                chunks = []
                async for e in obj:
                    chunks.append(e)
                return {"raw": b"".join(chunks).decode("utf-8", "ignore")}
            data = await _collect()
        else:
            data = obj

        return JSONResponse(data)

    finally:
        LATENCY.labels("/v1/chat/completions", "POST").observe(time.perf_counter() - t0)
        REQ_COUNTER.labels("/v1/chat/completions","POST","200").inc()
