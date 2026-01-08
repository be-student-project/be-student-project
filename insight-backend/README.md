# Insight Backend — Simulator and Functional Tests

> **[View API Reference](./API_REFERENCE.md)** - Documentation for all HTTP endpoints.

## Add the OPC UA simulator (optional)

Start only the simulator:
```bash
docker compose -f compose.yml -f compose.sim.yml up -d opc-sim
```

> Compose services can reach each other by service name (e.g., `opc-sim`) when on the same user-defined network. If the simulator isn’t up or not on the same network, DNS resolution fails and you’ll see “endpoint not resolvable.”

To run without a simulator, set:
```bash
# In compose for the 'insight' service (or environment)
OPCUA_MODE=off
```

---

## Optimization System

The Insight Backend includes a Bayesian Optimization system for adaptive parameter tuning.

- **[Optimization Documentation](optimization/README.md)**: Full guide on architecture, configuration, and algorithms.
- **[Algorithm Deep Dive](optimization/ALGORITHM.md)**: Details on the Bayesian optimization logic.
- **[WebIQ Guide](optimization/WEBIQ_GUIDE.md)**: How to use the HMI widgets.

---

## Functional Tests

### 2.1 MCP Tools (DB + Explain)

List tools:
```bash
curl -s -X POST http://localhost:8090/mcp \
  -H 'Content-Type: application/json' \
  -H 'MCP-Protocol-Version: 2025-06-18' \
  -d '{"jsonrpc":"2.0","id":"list-1","method":"tools/list"}' | jq .
```

Schema & SELECT (requires DB ready):

Schema:
```bash
curl -s -X POST http://localhost:8090/mcp \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":"s1","method":"tools/call","params":{"name":"get_database_schema_tables","arguments":{}}}' \
  | jq -r '.result.structuredContent.table_columns[:5]'
```

SELECT:
```bash
curl -s -X POST http://localhost:8090/mcp \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":"q1","method":"tools/call","params":{"name":"select_query","arguments":{"query":"SELECT * FROM MockSensors LIMIT 3"}}}' \
  | jq -r '.result.structuredContent.query_result'
```

Explain (pure MCP):
```bash
curl -s -X POST http://localhost:8090/mcp \
  -H 'Content-Type: application/json' \
  -d '{
    "jsonrpc":"2.0",
    "id":"ex-1",
    "method":"tools/call",
    "params":{
      "name":"explain_anomaly",
      "arguments":{
        "equipment_id":"Equipment_2",
        "score": 1.42,
        "threshold": 1.00,
        "per_feature": {"Temperature": 0.61, "Torque": 0.38, "Voltage": 0.27},
        "recent": {"Temperature": 82.3, "Torque": 0.19}
      }
    }
  }' | jq .
```

---

### 2.2 Insight API — Non-streaming

Detect (use any 60 samples; the example repeats a single sample):

Pseudocode idea:
```json
{
  "equipment_id": "Equipment_1",
  "features": ["Temperature","Pressure","Torque","Humidity","Voltage","Watts"],
  "samples": [ { "Temperature": 25, "Pressure": 1.1, "Torque": 50, "Humidity": 40, "Voltage": 220, "Watts": 1000 } ] * 60
}
```

Generate a minimal 60-length array:
```bash
python - <<'PY'
import json
s = {"Temperature":25,"Pressure":1.1,"Torque":50,"Humidity":40,"Voltage":220,"Watts":1000}
print(json.dumps({
  "equipment_id":"Equipment_1",
  "features":["Temperature","Pressure","Torque","Humidity","Voltage","Watts"],
  "samples":[s]*60
}))
PY > /tmp/detect.json
```

Run detect:
```bash
curl -s -X POST http://localhost:8088/detect \
  -H 'Content-Type: application/json' \
  --data-binary @/tmp/detect.json | jq .
```

Explain (non-streaming):
```bash
curl -s -X POST http://localhost:8088/explain \
  -H 'Content-Type: application/json' \
  -d '{
    "equipment_id":"Equipment_2",
    "per_feature":{"Temperature":0.61,"Torque":0.38,"Voltage":0.27},
    "score":1.42,
    "threshold":1.0,
    "recent":{"Temperature":82.3,"Torque":0.19}
  }' | jq .
```

---

### 2.3 Insight API — Streaming (SSE)

SSE requirements:
- Response header: `Content-Type: text/event-stream`
- Keep the connection open.
- Disable buffering/transform by proxies.
- Typical headers: `Cache-Control: no-cache` and `X-Accel-Buffering: no`
- Format: per HTML Living Standard (`text/event-stream`, `data:` lines, events separated by a blank line)

Use curl in no-buffer mode to see live chunks.

Live anomaly feed (if OPC UA sim is running):
```bash
curl --no-buffer -N http://localhost:8088/stream/sse
```

Streaming explanation:
```bash
curl --no-buffer -N -X POST http://localhost:8088/explain/stream \
  -H 'Content-Type: application/json' \
  -d '{
    "equipment_id":"Equipment_2",
    "per_feature":{"Temperature":0.61,"Torque":0.38,"Voltage":0.27},
    "score":1.42,
    "threshold":1.0,
    "recent":{"Temperature":82.3,"Torque":0.19}
  }'
```

> --no-buffer tells curl to flush each chunk as it arrives so you see the stream in real time.
