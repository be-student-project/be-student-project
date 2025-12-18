# Insight Stack

Unified, lightweight stack for:
- **MCP gateway** (FastAPI) exposing database-backed tools + a local LLM (llama.cpp via `llama-cpp-python`) in-process.
- **Insight backend** (FastAPI) providing anomaly scoring (LSTM-AE) and operator-facing explanations via MCP tools.
- **MySQL** for the sensor schema (with read-only LLM user provisioning).
- (Optional) **OPC UA simulator** to produce streaming values.

## Key Pieces

- **MCP server** (`mcp-server/app`):
  - JSON-RPC 2.0 endpoint at `POST /mcp` implementing `initialize`, `tools/list`, `tools/call`.
  - Local LLM loading in-process via `llama-cpp-python`.
  - Database tools for listing sensors and `explain_anomaly` tool.
  - **Trace Logging:** Supports tracking tool usage for UI visibility.

- **Insight backend** (`insight-backend`):
  - Anomaly scoring (LSTM-AE) and operator-facing explanations.
  - Endpoints: `/status`, `/detect`, `/explain`, and SSE streaming.
  - [Read more in insight-backend/README.md](insight-backend/README.md)

- **WebIQ HMI** (`webiq-llm-mcp`):
  - Frontend/HMI project for visualization.
  - Connects to the backend to display anomalies and advisor suggestions.

- **Compose files**
  - `compose.yml`: Production-like stacks.
  - `compose.sim.yml`: OPC UA simulator.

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

## Local Development Setup

To run components locally (without Docker) for development:

1.  **Python Environment**:
    It is recommended to use a virtual environment.
    ```bash
    python -m venv .venv
    # Windows:
    .venv\Scripts\activate
    # Linux/Mac:
    source .venv/bin/activate
    ```

2.  **Install Dependencies**:
    ```bash
    pip install -r requirements.txt
    # Or specific requirements for sub-modules
    pip install -r mcp-server/requirements.txt
    pip install -r insight-backend/requirements.txt
    ```

3.  **Environment Variables**:
    Ensure you set necessary environment variables or use a `.env` file (see `.env.example`).
    Key variables: `LLM_MODEL_PATH`, `DATABASE_URL`, `OPCUA_SERVER_URL`.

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

## Performance Profiles

The MCP server uses a unified performance profile system for all llama.cpp inference settings. This provides a single source of truth for configuration and supports two preset profiles optimized for different hardware.

### Available Profiles

#### `cpu_only` (default when no GPU detected)
Optimized for 8-16 core CPUs with 16-32 GB RAM. Prioritizes stability and consistent latency.
- Context window: 8192 tokens
- GPU layers: 0 (all CPU)
- Threads: auto-detect
- Batch size: 512
- **Performance**: 3-8 tokens/sec

#### `gpu_accel` (default when NVIDIA/AMD GPU detected)
Optimized for systems with 8-24 GB VRAM (e.g., NVIDIA RTX 3060, 4060 Ti, 4070, AMD RX 6000/7000).
- Context window: 16384 tokens
- GPU layers: -1 (offload all possible)
- Threads: 4
- Batch size: 512
- Flash attention: enabled
- **Performance**: 40-60+ tokens/sec (NVIDIA), 25-50 tokens/sec (AMD)

### Profile Selection

The system automatically detects available hardware and selects the appropriate profile:

1. **Auto-detection** (default): Checks for NVIDIA/AMD GPU → CPU (in that order)
2. **Explicit selection**: Set `PROFILE=cpu_only` or `PROFILE=gpu_accel`
3. **Environment overrides**: Individual settings can override profile defaults

### GPU Support and Prerequisites

The system supports GPU acceleration with the following hardware:

- **CPU-Only**: ✅ No prerequisites, works immediately (3-8 tokens/sec)
- **NVIDIA GPUs**: Works with `compose.yml` on WSL2/Linux/Windows (requires NVIDIA Driver + Docker GPU support) (40-60+ tokens/sec)
- **AMD GPUs**: Supported via ROCm on native Linux (requires ROCm installation) (25-50 tokens/sec)

**📌 IMPORTANT: What to install locally?** → **[mcp-server/PREREQUISITES.md](GPU_PREREQUISITES.md)**


**📚 General GPU Setup**: [mcp-server/GPU_SETUP_GUIDE.md](mcp-server/GPU_SETUP_GUIDE.md)

**Quick Reference**: [mcp-server/GPU_QUICK_REFERENCE.md](mcp-server/GPU_QUICK_REFERENCE.md)

### Environment Variables

#### Profile Selection
- `PROFILE`: Select profile (`cpu_only`, `gpu_accel`, or `auto` [default])

#### Model Configuration
- `MODEL` or `MODEL_PATH`: Path to GGUF model file
- `LLAMACPP_CHAT_FORMAT` or `LLAMA_CHAT_FORMAT`: Chat template name

#### Context and Memory
- `LLAMACPP_N_CTX`: Context window size (tokens)
- `LLAMACPP_N_BATCH`: Batch size for prompt processing
- `LLAMACPP_N_UBATCH`: Micro-batch size

#### CPU Settings
- `LLAMACPP_N_THREADS`: Number of CPU threads (default: auto-detect)
- `LLAMACPP_NUMA`: Enable NUMA support (`true`/`false`)

#### GPU Settings
- `LLAMACPP_N_GPU_LAYERS`: Number of layers to offload to GPU (-1 = all)
- `LLAMACPP_LOW_VRAM`: Enable low VRAM mode (`true`/`false`)

#### Memory Management
- `LLAMACPP_USE_MLOCK`: Lock model in RAM (`true`/`false`)
- `LLAMACPP_USE_MMAP`: Memory-map model file (`true`/`false`)
- `LLAMACPP_F16_KV`: Use F16 for KV cache (`true`/`false`)

#### Advanced Features
- `LLAMACPP_FLASH_ATTN`: Enable flash attention (`true`/`false`)
- `LLAMACPP_ROPE_FREQ_SCALE`: RoPE frequency scaling factor
- `LLAMACPP_ROPE_FREQ_BASE`: RoPE frequency base

#### Inference Parameters
- `LLM_TEMP`: Sampling temperature (default: 0.2)
- `LLM_TOP_P`: Top-p sampling (default: 0.95)
- `LLM_MAX_TOKENS`: Maximum output tokens (default: 256)

### Docker Compose Examples

#### Use CPU-only profile explicitly
```yaml
services:
  mcp_server:
    environment:
      - PROFILE=cpu_only
      - LLAMACPP_N_CTX=4096
```

#### Use GPU profile with custom settings
```yaml
services:
  mcp_server:
    environment:
      - PROFILE=gpu_accel
      - LLAMACPP_N_GPU_LAYERS=35  # Partial offload
      - LLAMACPP_N_CTX=8192
      - LLM_MAX_TOKENS=1024
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: 1
              capabilities: [gpu]
```

#### Override individual settings
```yaml
services:
  mcp_server:
    environment:
      - PROFILE=auto  # Auto-detect, then override
      - MODEL=/models/custom-model.gguf
      - LLAMACPP_N_THREADS=8
      - LLM_TEMP=0.3
      - LLM_MAX_TOKENS=1024
```

### Startup Logging

The effective profile configuration is logged at startup:

```
INFO:config.load_perf:Auto-detected GPU, using gpu_accel profile
INFO:config.load_perf:Applied 2 environment override(s) to gpu_accel profile
INFO:config.load_perf:Effective profile: gpu_accel | model=Qwen3-8B-Q4_K_M.gguf | n_ctx=16384 | n_gpu_layers=-1 | n_threads=4 | temp=0.2 | max_tokens=256
```

### Testing Configuration

Run the smoke test to verify your configuration:

```bash
cd mcp-server
python tests/test_perf_profiles.py
```

Or within Docker:

```bash
docker exec mcp_server python /app/tests/test_perf_profiles.py
```

## Notes and References

- The app uses FastAPI’s current **lifespan** behavior; the older `@app.on_event` startup/shutdown APIs are deprecated in newer FastAPI versions. See FastAPI’s docs for lifespan guidance. [Docs cite]
- MCP server exposes Prometheus metrics using `prometheus_client.generate_latest` with `CONTENT_TYPE_LATEST`. [Docs cite]
- `llama-cpp-python` is used in-process to load the GGUF model (`llama_cpp.Llama(model_path=...)`). [Docs cite]
- SSE responses use `Content-Type: text/event-stream`. [Docs cite]