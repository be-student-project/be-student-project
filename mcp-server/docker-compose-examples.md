# Performance Profile Examples for Docker Compose

## Example 1: Auto-Detection (Recommended)

Let the system automatically detect GPU and select the best profile:

```yaml
version: '3.8'

services:
  mcp_server:
    build:
      context: ./mcp-server
      dockerfile: app/Dockerfile
    ports:
      - "8090:8090"
    volumes:
      - ./mcp-server/models:/models
    environment:
      # No PROFILE specified - auto-detects
      - DB_URL=mysql://root:yourpassword@mysql:3306/insight_db
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: 1
              capabilities: [gpu]
```

## Example 2: Explicit CPU-Only

Force CPU-only inference, even if GPU is available:

```yaml
version: '3.8'

services:
  mcp_server:
    build: ./mcp-server/app
    ports:
      - "8090:8090"
    volumes:
      - ./mcp-server/models:/models
    environment:
      - PROFILE=cpu_only
      - LLAMACPP_N_THREADS=12  # Override thread count
      - DB_URL=mysql://root:yourpassword@mysql:3306/insight_db
```

## Example 3: GPU Acceleration with Overrides

Use GPU profile but customize specific settings:

```yaml
version: '3.8'

services:
  mcp_server:
    build: ./mcp-server/app
    ports:
      - "8090:8090"
    volumes:
      - ./mcp-server/models:/models
    environment:
      - PROFILE=gpu_accel
      - LLAMACPP_N_GPU_LAYERS=35  # Partial offload (not all layers)
      - LLAMACPP_N_CTX=8192       # Smaller context than default
      - LLM_MAX_TOKENS=512        # More output tokens
      - DB_URL=mysql://root:yourpassword@mysql:3306/insight_db
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: 1
              capabilities: [gpu]
```

## Example 4: Custom Model with Auto-Detection

Use a different model while keeping auto-detection:

```yaml
version: '3.8'

services:
  mcp_server:
    build: ./mcp-server/app
    ports:
      - "8090:8090"
    volumes:
      - ./mcp-server/models:/models
    environment:
      - MODEL=/models/llama-3.1-8b-instruct-q4_k_m.gguf
      - LLAMACPP_CHAT_FORMAT=llama-3
      - DB_URL=mysql://root:yourpassword@mysql:3306/insight_db
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: 1
              capabilities: [gpu]
```

## Example 5: Development Setup with Fast Inference

Optimized for development speed:

```yaml
version: '3.8'

services:
  mcp_server:
    build: ./mcp-server/app
    ports:
      - "8090:8090"
    volumes:
      - ./mcp-server/models:/models
      - ./mcp-server/app:/app  # Mount for hot reload
    environment:
      - PROFILE=gpu_accel
      - LLAMACPP_N_CTX=4096      # Smaller context for speed
      - LLM_MAX_TOKENS=128       # Shorter responses
      - LLM_TEMP=0.1             # More deterministic
      - MCP_TRACE=1              # Enable tracing
      - LOG_LEVEL=DEBUG
      - DB_URL=mysql://root:yourpassword@mysql:3306/insight_db
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: 1
              capabilities: [gpu]
```

## Example 6: Production Setup with Stability Focus

Conservative settings for production reliability:

```yaml
version: '3.8'

services:
  mcp_server:
    build: ./mcp-server/app
    ports:
      - "8090:8090"
    volumes:
      - ./mcp-server/models:/models:ro  # Read-only
    environment:
      - PROFILE=cpu_only
      - LLAMACPP_N_CTX=8192
      - LLAMACPP_N_THREADS=8
      - LLAMACPP_USE_MLOCK=true   # Lock model in RAM
      - LLM_TEMP=0.2              # Conservative sampling
      - LLM_MAX_TOKENS=256
      - MCP_TRACE=0               # Disable tracing overhead
      - LOG_LEVEL=INFO
      - DB_URL=mysql://llm_user:${LLM_USER_PASSWORD}@mysql:3306/insight_db
    restart: unless-stopped
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8090/health"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 60s
```

## Example 7: Multi-GPU Setup (Advanced)

Use multiple GPUs with tensor splitting:

```yaml
version: '3.8'

services:
  mcp_server:
    build: ./mcp-server/app
    ports:
      - "8090:8090"
    volumes:
      - ./mcp-server/models:/models
    environment:
      - PROFILE=gpu_accel
      - CUDA_VISIBLE_DEVICES=0,1  # Use two GPUs
      - LLAMACPP_N_GPU_LAYERS=-1  # Offload all layers
      - DB_URL=mysql://root:yourpassword@mysql:3306/insight_db
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: 2
              capabilities: [gpu]
```

## Example 8: Intel Arc GPU (e.g., B580)

Use Intel Arc GPU for acceleration with SYCL backend:

```yaml
version: '3.8'

services:
  mcp_server:
    build:
      context: ./mcp-server/app
      dockerfile: Dockerfile.intel  # Special Dockerfile with SYCL support
    ports:
      - "8090:8090"
    volumes:
      - ./mcp-server/models:/models
    environment:
      - PROFILE=intel_gpu
      - MODEL=/models/Qwen3-8B-Q4_K_M.gguf
      - LLAMACPP_N_GPU_LAYERS=-1   # Offload all layers to Intel GPU
      - DB_URL=mysql://root:yourpassword@mysql:3306/insight_db
      # Optional: Select specific GPU if you have multiple
      # - ZE_AFFINITY_MASK=0
    devices:
      - /dev/dri:/dev/dri  # Required for Intel GPU access
```

**Prerequisites**:
- Intel Graphics Driver with Level Zero support
- Intel oneAPI Base Toolkit installed
- WSL 2 with Intel GPU support (Windows) or native Linux
- See `GPU_SETUP_GUIDE.md` for detailed setup instructions

## Example 9: Low VRAM Mode

For GPUs with limited VRAM (4-8 GB):

```yaml
version: '3.8'

services:
  mcp_server:
    build: ./mcp-server/app
    ports:
      - "8090:8090"
    volumes:
      - ./mcp-server/models:/models
    environment:
      - PROFILE=gpu_accel
      - LLAMACPP_N_GPU_LAYERS=20   # Partial offload
      - LLAMACPP_N_CTX=4096        # Smaller context
      - LLAMACPP_LOW_VRAM=true     # Enable low VRAM mode
      - LLAMACPP_N_BATCH=256       # Smaller batches
      - LLAMACPP_N_UBATCH=128
      - DB_URL=mysql://root:yourpassword@mysql:3306/insight_db
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: 1
              capabilities: [gpu]
```

## Testing Your Configuration

After starting the service, check the logs to see the effective configuration:

```bash
docker compose logs mcp_server | grep "Effective profile"
```

You should see output like:
```
INFO:config.load_perf:Effective profile: gpu_accel | model=Qwen3-8B-Q4_K_M.gguf | n_ctx=16384 | n_gpu_layers=-1 | n_threads=4 | temp=0.2 | max_tokens=256
```

Test the service:
```bash
# Health check
curl http://localhost:8090/health

# Check model is loaded (will trigger lazy loading)
curl -X POST http://localhost:8090/mcp \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":"1","method":"initialize"}'
```

