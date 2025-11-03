# Insight Stack (Compose)

This repo ships:
- `compose.yml` → production-like stack (**MCP**, **MySQL**, **insight-backend**) with the LLM loaded **in-process** via `llama-cpp-python` (no separate llama.cpp server).
- `compose.sim.yml` → **OPC UA simulator** (optional; dev only).

> Containers discover each other by **service name** on the `iotmesh` network.  
> Relative paths resolve from the first Compose file you pass with `-f`.

## Prereqs

- Docker & Docker Compose v2
- Network:
```bash
docker network create iotmesh || true
```
- LLM model file (place a GGUF in):
```
mcp-server/models/Qwen3-8B-Q4_K_M.gguf
```
- (Dev/optional) Trained insight model artifacts:
```
insight-backend/models/
insight-backend/artifacts/
```
If you haven’t trained yet, see “Train inside container” below.

## Environment

The main Compose file expects a `.env` containing DB credentials:
```dotenv
DB_NAME=...
DB_USER=...
DB_PSW=...
DB_DRV=mysql+mysqldb
DB_LLM_USER=llm_ro
DB_LLM_PSW=...
```

MCP service picks up:
```dotenv
MODEL=/models/Qwen3-8B-Q4_K_M.gguf
LLM_TEMP=0.2
LLM_TOP_P=0.95
LLM_MAX_TOKENS=256
```

Insight service picks up:
```dotenv
EXPLAIN_PROVIDER=mcp
MCP_BASE_URL=http://mcp:8090
OPCUA_ENDPOINT=opc.tcp://opc-sim:4840/freeopcua/server/
OPCUA_NS_INDEX=2
OPCUA_EQUIPMENT=Equipment_1,Equipment_2,Equipment_3
OPCUA_POLL_INTERVAL=1.0
```

## Bring up the main stack

```bash
docker compose -f compose.yml up -d --build
```

### Health checks

MCP:
```bash
curl -s http://localhost:8090/health
curl -s http://localhost:8090/db/ready
```

Insight:
```bash
curl -s http://localhost:8088/status
```

Expected examples:
```json
{"status":"ok"}
```
```json
{"ok":true}
```
```json
{"ok":true,"features":[...],"seq_len":60,"threshold":...,"explain_provider":"mcp"}
```

### Metrics

- MCP metrics:
```bash
curl -s http://localhost:8090/metrics
```

- Insight metrics:
```bash
curl -s http://localhost:8088/metrics
```

## (Optional) Bring up the OPC UA simulator

```bash
docker compose -f compose.sim.yml up -d --build
```

Default endpoint (inside the network):
```
opc.tcp://opc-sim:4840/freeopcua/server/
```

## Smoke Tests

1) List MCP tools
```bash
curl -s -X POST http://localhost:8090/mcp \
  -H 'Content-Type: application/json' -H 'MCP-Protocol-Version: 2025-06-18' \
  -d '{"jsonrpc":"2.0","id":"list-1","method":"tools/list"}'
```

2) Explain anomaly (direct tools/call)
```bash
curl -s -X POST http://localhost:8090/mcp \
  -H 'Content-Type: application/json' -H 'MCP-Protocol-Version: 2025-06-18' \
  -d '{"jsonrpc":"2.0","id":"ex-1","method":"tools/call","params":{"name":"explain_anomaly","arguments":{
    "equipment_id":"Equipment_2",
    "score": 1.42,
    "threshold": 1.00,
    "per_feature": {"Temperature":0.61,"Humidity":0.38,"Watts":0.27},
    "recent": {"Temperature":82.3, "Humidity":33.5}
  }}}'
```

3) Insight non-stream explain
```bash
curl -s -X POST http://localhost:8088/explain \
  -H 'Content-Type: application/json' \
  -d '{"equipment_id":"Equipment_2","per_feature":{"Temperature":0.61,"Humidity":0.38,"Watts":0.27},"score":1.42,"threshold":1.00,"recent":{"Temperature":82.3,"Humidity":33.5}}'
```

4) SSE: Insight live anomaly events (if simulator is up)
```bash
curl -N http://localhost:8088/stream/sse
```

5) SSE: On-demand explanation (GET)  
Prepare compact URL-safe base64 without `=` padding:
```python
import base64, json
pf = {"Temperature":0.61,"Humidity":0.38,"Watts":0.27}
rv = {"Temperature":82.3,"Humidity":33.5}
enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
print("pf="+enc(pf))
print("rv="+enc(rv))
```

Then:
```bash
curl -N "http://localhost:8088/explain/stream/get?equipment_id=Equipment_2&score=1.42&threshold=1.00&$(python - <<'PY'
import base64, json
pf = {"Temperature":0.61,"Humidity":0.38,"Watts":0.27}
rv = {"Temperature":82.3,"Humidity":33.5}
enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
print(f'pf={enc(pf)}&rv={enc(rv)}')
PY
)"
```

## Observability: Which Tools Did the LLM Use?

- Direct MCP trace (if you enabled `/traces` in MCP):
```bash
curl -s http://localhost:8090/traces | python -m json.tool
```

- Logs (no `jq` required):
```bash
docker logs -f mcp_server | grep -E "TOOL_CALL|tools/call|explain_anomaly"
```

- Insight API returns the final text; for the raw tool result (including `structuredContent`), call the MCP tool directly (see tests above).

## Train the LSTM Model (inside the container)

If the `training` module is present, you can train from within `insight` and persist to the mounted host paths:

```bash
docker compose -f compose.yml run --rm insight
```
```bash
python -m training.train --epochs 8 --seq-len 60 --samples 20000 --quantile 0.995
```

Artifacts should appear under:
```
insight-backend/models/
insight-backend/artifacts/
```

Then restart:
```bash
docker compose -f compose.yml up -d
```

## Tear Down

```bash
docker compose -f compose.yml down
docker compose -f compose.sim.yml down
```

## References

- FastAPI lifespan & deprecation of `on_event`: see the FastAPI reference for current guidance. [Docs cite]
- Docker Compose `healthcheck` fields (`interval`, `timeout`, `retries`, `start_period`): see Docker’s Compose file reference. [Docs cite]
- Prometheus Python client (`generate_latest`, `CONTENT_TYPE_LATEST`): official client docs. [Docs cite]
- `llama-cpp-python` usage (`Llama(model_path=...)`): project API docs. [Docs cite]
- SSE uses `Content-Type: text/event-stream`: standard SSE guidance. [Docs cite]
