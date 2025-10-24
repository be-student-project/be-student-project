# Insight Stack (Compose)

This repo ships two Compose files:

- `compose.yml` → production-like stack (llama.cpp runtime, MCP gateway, MySQL, insight-backend)
- `compose.sim.yml` → OPC UA simulator (optional; run in dev only)

> Containers auto-discover each other by service name (for example, `http://mcp:8090`) on the default network. You do not need IPs.  
> Relative paths are resolved from the Compose file’s directory. When multiple files are provided with `-f`, relative paths resolve against the first file.  
>
> Sources: Docker docs.

## Prereqs

- `./mcp-server/models/Qwen3-8B-Q4_K_M.gguf` (or update the filename in `compose.yml`)
- (Dev) Trained model in `./insight-backend/models` and `./insight-backend/artifacts`  
  If you haven’t trained yet, see “Train inside container” below.

## Bring up the main stack

```bash
docker compose -f compose.yml up -d --build
```

### Health checks

```bash
# MCP gateway (host → container port mapped 8090:8090)
curl http://localhost:8090/health

# insight-backend API
curl http://localhost:8088/status
```

Expected:

```json
// MCP
{"status":"ok"}

// Insight (example snippet)
{"explain_provider":"mcp","model":"Qwen3-8B-...","status":"ok", "...": "..."}
```

## (Optional) Bring up the simulator

```bash
docker compose -f compose.sim.yml up -d --build
```

The insight container defaults:

```text
OPCUA_ENDPOINT=opc.tcp://opc-sim:4840/freeopcua/server/
```

## Smoke tests

1) Live event stream (SSE)

```bash
curl -N http://localhost:8088/stream/sse
```

Expected:

```text
event: hello
data: {"type":"score", ...}
data: {"type":"score", ...}
...
```

2) On-demand streamed explanation (GET-friendly SSE)

```bash
# Build compact b64 params (example on Linux/mac; use any b64 tool)
pf=$(printf '{"Temperature":0.5,"Pressure":0.1,"Torque":1.2,"Humidity":0.6,"Voltage":0.3,"Watts":0.8}' | base64 | tr '+/' '-_' | tr -d '=')
rv=$(printf '{"Temperature":24.1,"Pressure":1.03,"Torque":72.0,"Humidity":33.1,"Voltage":221.0,"Watts":1450.0}' | base64 | tr '+/' '-_' | tr -d '=')

curl -N "http://localhost:8088/explain/stream/get?equipment_id=Equipment_1&score=1.1&threshold=0.8&pf=$pf&rv=$rv"
```

You’ll see SSE frames streaming back (token-by-token if MCP streams).

3) Non-stream explanation (POST)

```bash
curl -s -X POST http://localhost:8088/explain \
  -H "Content-Type: application/json" \
  -d '{"equipment_id":"Equipment_1","per_feature":{"Temperature":0.5,"Pressure":0.1,"Torque":1.2,"Humidity":0.6,"Voltage":0.3,"Watts":0.8},"score":1.1,"threshold":0.8,"recent":{"Temperature":24.1,"Pressure":1.03,"Torque":72.0,"Humidity":33.1,"Voltage":221.0,"Watts":1450.0}}'
```

## Train inside the container (optional)

If you haven’t trained locally yet, you can train in the insight container and persist artifacts on the host (we mount `./insight-backend/models` and `./insight-backend/artifacts`):

```bash
docker compose -f compose.yml run --rm insight \
  python -m training.train --epochs 8 --seq-len 60 --samples 20000 --quantile 0.995
```

Then (re)start the stack:

```bash
docker compose -f compose.yml up -d
```

## Tear down

```bash
docker compose -f compose.yml down
docker compose -f compose.sim.yml down
```
