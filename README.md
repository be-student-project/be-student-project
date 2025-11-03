# Insight Stack

Unified, lightweight stack for:
- **MCP gateway** (FastAPI) exposing database-backed tools + a local LLM (llama.cpp via `llama-cpp-python`) in-process.
- **Insight backend** (FastAPI) providing anomaly scoring (LSTM-AE) and operator-facing explanations via MCP tools.
- **MySQL** for the sensor schema (with read-only LLM user provisioning).
- (Optional) **OPC UA simulator** to produce streaming values.

## Key Pieces

- **MCP server** (`mcp-server/app`):
  - JSON-RPC 2.0 endpoint at `POST /mcp` implementing `initialize`, `tools/list`, `tools/call`.
  - Local LLM loading in-process via `llama-cpp-python` (no external llama.cpp server needed).
  - Database tools for listing sensors, reading rows, executing read-only `SELECT`, and an `explain_anomaly` tool.
  - Health, metrics, and DB readiness endpoints.

- **Insight backend** (`insight-backend`):
  - `/status`, `/detect`, `/explain` (non-stream), `/explain/stream` and `/explain/stream/get` (SSE).
  - Streams live anomaly scores via SSE and WS if connected to an OPC UA source.

- **Compose files**
  - `compose.yml`: production-like stack (MCP + DB + Insight).
  - `compose.sim.yml`: optional OPC UA simulator.

## Quick Start

1) Ensure the shared network exists:
```bash
docker network create iotmesh || true
```

2) Place a model file (e.g. `Qwen3-8B-Q4_K_M.gguf`) in:
```
mcp-server/models/
```

3) Start the main stack:
```bash
docker compose -f compose.yml up -d --build
```

4) Health checks:
```bash
curl -s http://localhost:8090/health
curl -s http://localhost:8090/db/ready
curl -s http://localhost:8088/status
```

5) (Optional) Start the OPC UA simulator:
```bash
docker compose -f compose.sim.yml up -d --build
```

## Verifying LLM Tool Use

- List tools:
```bash
curl -s -X POST http://localhost:8090/mcp \
  -H 'Content-Type: application/json' -H 'MCP-Protocol-Version: 2025-06-18' \
  -d '{"jsonrpc":"2.0","id":"list-1","method":"tools/list"}'
```

- Call the `explain_anomaly` tool directly:
```bash
curl -s -X POST http://localhost:8090/mcp \
  -H 'Content-Type: application/json' -H 'MCP-Protocol-Version: 2025-06-18' \
  -d '{"jsonrpc":"2.0","id":"ex-1","method":"tools/call","params":{"name":"explain_anomaly","arguments":{
    "equipment_id":"Equipment_2",
    "score": 1.42,
    "threshold": 1.00,
    "per_feature": {"Temperature":0.61,"Humidity":0.38,"Watts":0.27},
    "recent": {"Temperature": 82.3, "Humidity": 33.5}
  }}}'
```

- From the Insight API (non-stream):
```bash
curl -s -X POST http://localhost:8088/explain \
  -H 'Content-Type: application/json' \
  -d '{"equipment_id":"Equipment_2","per_feature":{"Temperature":0.61,"Humidity":0.38,"Watts":0.27},"score":1.42,"threshold":1.00,"recent":{"Temperature":82.3,"Humidity":33.5}}'
```

- Optional trace buffer (if enabled in MCP):
  - `GET /traces` returns recent tool calls:
```bash
curl -s http://localhost:8090/traces | python -m json.tool
```

  If you didn’t add the trace route, you can also watch container logs:
```bash
docker logs -f mcp_server
```

## Notes and References

- The app uses FastAPI’s current **lifespan** behavior; the older `@app.on_event` startup/shutdown APIs are deprecated in newer FastAPI versions. See FastAPI’s docs for lifespan guidance. [Docs cite]
- MCP server exposes Prometheus metrics using `prometheus_client.generate_latest` with `CONTENT_TYPE_LATEST`. [Docs cite]
- `llama-cpp-python` is used in-process to load the GGUF model (`llama_cpp.Llama(model_path=...)`). [Docs cite]
- SSE responses use `Content-Type: text/event-stream`. [Docs cite]