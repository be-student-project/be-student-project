# Configuration Reference

This document lists theFor a quick start, copy the example file:
```bash
cp .env.example .env
```

## Environment Variables (.env)
d to configure the Insight Stack services. These variables are typically set in `compose.yml`, `sim.env`, or `.env`.

## MCP Server

| Variable | Default | Description |
|----------|---------|-------------|
| `MODEL` | `/models/Qwen3-8B-Q4_K_M.gguf` | Path to the GGUF model file within the container. |
| `PROFILE` | `auto` | Performance profile: `cpu_only`, `gpu_accel`, or `auto`. |
| `LOG_LEVEL` | `INFO` | Logging verbosity (`DEBUG`, `INFO`, `WARNING`, `ERROR`). |
| `MCP_TRACE` | `1` | Enable MCP tool tracing (`1` to enable). |
| `MCP_TRACES_MAX` | `200` | Maximum number of traces to keep in memory. |
| `AGENT_LOGGING_ENABLED` | `true` | Enable logging of agent interactions. |
| `AGENT_LOG_PATH` | `/logs/agent.log` | Path to the agent log file. |
| `DB_LLM_AUTH_PLUGIN` | `caching_sha2_password` | MySQL authentication plugin for the LLM user. |

## Insight Backend

| Variable | Default | Description |
|----------|---------|-------------|
| `EXPLAIN_PROVIDER` | `mcp` | Provider for explanations (`mcp` is the standard integration). |
| `MCP_BASE_URL` | `http://mcp:8090` | URL of the MCP server. |
| `MODEL` | `/models/Qwen3-8B-Q4_K_M.gguf` | Model path sent in MCP requests (must match MCP Side). |
| `MODEL_FEATURES` | *(See config.py)* | Comma-separated list of features expected by the LSTM model. |
| `INSIGHT_ADVISOR_SCORE_MARGIN` | `1.05` | Margin above threshold to trigger advisor analysis (default was 0.05). |
| `INSIGHT_ADVISOR_URL` | `http://mcp:8090/advisor/suggest` | Endpoint for the anomaly advisor. |
| `OPTIMIZATION_INTERVAL_SEC` | `120.0` | Interval in seconds between optimization runs. |
| `OPTIMIZATION_COOLDOWN_SEC` | `240.0` | Cooldown period after an optimization action. |
| `DB_HOST` | `db` | Database hostname. |
| `DB_USER` | *(Required)* | Database username (from `.env`). |
| `DB_PSW` | *(Required)* | Database password (from `.env`). |

## Optimization (Insight Backend)
> See **[Optimization Configuration](insight-backend/optimization/CONFIGURATION.md)** for the complete list of settings, target weights, and algorithm parameters.

| Variable | Default | Description |
|----------|---------|-------------|
| `OPTIMIZATION_ENABLED` | `off` | Master switch to enable the optimizer loop. |
| `OPTIMIZATION_MODE` | `bayesian` | Algorithm: `bayesian` (recommended), `explore`, `exploit`, or `balanced`. |
| `OPTIMIZATION_INTERVAL_SEC` | `60.0` | Seconds between optimization episodes. |

## Simulator

| Variable | Default | Description |
|----------|---------|-------------|
| `EQUIP` | `3` | Number of machines to simulate in live mode. |
| `INTERVAL` | `1.0` | Simulation step interval in seconds. |
| `HIST_FORCE_REGEN` | `false` | Force regeneration of historical data on startup. |
| `HIST_STEPS` | `7200` | Number of steps for historical data generation. |

## Database

| Variable | Default | Description |
|----------|---------|-------------|
| `MYSQL_ROOT_PASSWORD` | *(Required)* | Root password for MySQL. |
| `MYSQL_DATABASE` | `insight` | Name of the application database. |
| `DB_BIND_PORT` | `8082` | Host port to bind MySQL to. |

## Shared

| Variable | Default | Description |
|----------|---------|-------------|
| `LLM_MODEL_PATH` | *(User env)* | Local path to the GGUF model to mount into containers. |
