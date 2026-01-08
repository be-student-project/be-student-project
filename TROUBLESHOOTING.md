# Troubleshooting Guide

Common issues and solutions for the Insight Stack.

> For **Optimization System** issues (Bayesian optimizer, suggestions, WebIQ widgets), see **[Optimization Troubleshooting](insight-backend/optimization/TROUBLESHOOTING.md)**.

## Connectivity Issues

### "Endpoint not resolvable" (OPC UA)
**Symptom:** The backend logs show errors trying to connect to `opc.tcp://opc-sim:4840`.
**Cause:**
1. The `opc-sim` container is not running.
2. The `insight-backend` and `opc-sim` are not on the same Docker network (`iotmesh`).
**Solution:**
- Run `docker compose -f compose.sim.yml up -d` to start the simulator.
- Ensure all compose files are run together or use the same `networks` configuration.

### "Connection refused" (Database)
**Symptom:** Services fail to start with DB connection errors.
**Cause:** The MySQL container is not yet ready to accept connections when dependent services start, or the healthcheck hasn't passed.
**Solution:**
- The `compose.yml` includes `depends_on: { condition: service_healthy }` for the DB. Wait a few moments.
- Check DB logs: `docker logs mysql_db`.

## LLM & MCP Issues

### "Model file not found"
**Symptom:** `mcp-server` crashes with an error about the model path.
**Cause:** The model file is not mounted correctly to `/models` in the container.
**Solution:**
- Ensure `LLM_MODEL_PATH` in your `.env` or environment points to a valid local directory containing `.gguf` files.
- Ensure the `MODEL` variable in `compose.yml` matches the filename in that directory.

### "Explain failed" / "Provider error"
**Symptom:** `/explain` endpoint returns an error.
**Cause:** The MCP server is unreachable or the LLM is overloaded.
**Solution:**
- Check `mcp-server` logs via `docker logs mcp_server`.
- Verify the connection: `curl http://localhost:8090/status`.

## GPU Issues

### "Found no NVIDIA driver on your system"
**Symptom:** GPU container falls back to CPU or crashes.
**Cause:** NVIDIA drivers not installed on host or NVIDIA Container Toolkit not configured.
**Solution:**
- See **[GPU_PREREQUISITES.md](GPU_PREREQUISITES.md)**.
- Verify with `nvidia-smi` on the host.

### Slow Inference (CPU speed) despite GPU config
**Symptom:** `mcp-server` logs show `cpu_only` profile selected.
**Cause:** Auto-detection failed to find a GPU.
**Solution:**
- Force the profile: Set `PROFILE=gpu_accel` in `compose.yml` (and ensures `deploy.resources` are set).
