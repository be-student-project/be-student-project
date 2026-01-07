# AI-Powered Optimization System

> Bayesian optimization for industrial production systems with adaptive learning, OPC UA integration, and operator-friendly WebIQ interface.

## Quick Navigation

| Document | Audience | Description |
|----------|----------|-------------|
| **[Getting Started](#getting-started)** | Everyone | Quick setup and overview |
| **[Architecture](#architecture)** | Developers | System components and data flow |
| **[Configuration](./CONFIGURATION.md)** | Admins | All settings and environment variables |
| **[WebIQ Widget Guide](./WEBIQ_GUIDE.md)** | Operators/Integrators | HMI widget usage and customization |
| **[Algorithm Deep Dive](./ALGORITHM.md)** | Data Scientists | Bayesian optimization and adaptive learning |
| **[Database Reference](./DATABASE.md)** | Developers/DBAs | Schema, queries, and maintenance |
| **[Troubleshooting](./TROUBLESHOOTING.md)** | Everyone | Common issues and solutions |

---

## Getting Started

### What This System Does

The optimization system automatically learns the best machine settings to:
- **Maximize throughput** (production rate)
- **Minimize anomalies** (quality issues)
- **Reduce scrap/waste**
- **Avoid alarm conditions**

It does this by:
1. Running short **episodes** (30 seconds) with different parameter combinations
2. Measuring the results using **ML anomaly detection**
3. Learning which settings work best using **Bayesian optimization**
4. Presenting **suggestions** to operators via the HMI

### 5-Minute Setup

```bash
# 1. Start the system
docker compose up -d

# 2. Enable optimization (in compose.yml or runtime)
OPTIMIZATION_ENABLED=on

# 3. View in WebIQ
# Navigate to the Optimization Settings widget
```

### Key Concepts

| Term | Definition |
|------|------------|
| **Episode** | A 30-second measurement period with specific settings |
| **Reward** | Score combining throughput, anomalies, alarms, scrap (higher = better) |
| **Suggestion** | AI recommendation to change a parameter |
| **Confidence** | How sure the AI is (0-100%) based on historical data |

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                        WebIQ HMI                                │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐          │
│  │   Overview   │  │   Settings   │  │  Suggestions │          │
│  │   Dashboard  │  │   Widget     │  │    Popup     │          │
│  └──────┬───────┘  └──────┬───────┘  └──────┬───────┘          │
└─────────┼─────────────────┼─────────────────┼──────────────────┘
          │                 │                 │
          ▼                 ▼                 ▼
┌─────────────────────────────────────────────────────────────────┐
│                     FastAPI Backend (:8088)                     │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────────────────┐ │
│  │ /optimization│  │/optimization│  │   Optimization Runner   │ │
│  │  /status    │  │/capabilities│  │   (Background Loop)     │ │
│  │  /config    │  │/suggestions │  │                         │ │
│  └─────────────┘  └─────────────┘  └───────────┬─────────────┘ │
└────────────────────────────────────────────────┼────────────────┘
                                                 │
          ┌──────────────────────────────────────┼──────────────┐
          │                                      ▼              │
          │  ┌─────────────────┐    ┌─────────────────────────┐ │
          │  │  OPC UA Server  │◄───│   Bayesian Optimizer    │ │
          │  │   (Simulator)   │    │   (Gaussian Process)    │ │
          │  └────────┬────────┘    └─────────────────────────┘ │
          │           │                                         │
          │           ▼                                         │
          │  ┌─────────────────┐    ┌─────────────────────────┐ │
          │  │  ML Anomaly     │    │      MySQL Database     │ │
          │  │  Detection      │    │  (Episodes, Suggestions)│ │
          │  └─────────────────┘    └─────────────────────────┘ │
          └─────────────────────────────────────────────────────┘
```

### Data Flow

1. **Runner Loop** runs every `OPTIMIZATION_INTERVAL_SEC` (default: 60s)
2. **Bayesian Optimizer** suggests next parameter combination to try
3. **Episode Backend** writes setpoints to OPC UA, waits, collects telemetry
4. **Reward Function** computes score from throughput, anomalies, alarms, scrap
5. **Optimizer** learns from result, updates Gaussian Process model
6. **Suggestion Generator** creates operator-friendly recommendations
7. **Database** stores episode history and suggestions
8. **WebIQ** displays status, parameters, and pending suggestions

---

## Core Features

### 1. Dynamic Parameter Discovery

The system automatically discovers writable parameters from any OPC UA server—no hardcoded tag lists required.

```bash
# Query discovered parameters
curl http://localhost:8088/optimization/capabilities
```

See: [Dynamic Discovery Details](./ALGORITHM.md#dynamic-parameter-discovery)

### 2. Adaptive Learning

The optimizer continuously improves by learning:
- **Optimal parameter bounds** from successful episodes
- **Reward weights** (throughput vs. quality priorities)
- **Exploration strategy** (when to try new things vs. exploit known good settings)

See: [Adaptive Optimization](./ALGORITHM.md#adaptive-learning)

### 3. Configurable Optimization Targets

Map any OPC UA tag as an optimization goal:

```json
// shared/optimization_config.json
{
  "optimization_targets": {
    "targets": {
      "throughput": {
        "enabled": true,
        "weight": 0.5,
        "source_tag": "BagCount",
        "direction": "maximize"
      }
    }
  }
}
```

See: [Target Configuration](./CONFIGURATION.md#optimization-targets)

### 4. Operator-Friendly WebIQ Interface

- **Overview Dashboard**: KPIs, charts, gauges
- **Parameter Grid**: All parameters with current values and limits
- **Suggestion Popup**: Detailed recommendation with accept/reject
- **Hidden Parameters**: Admin and operator can hide irrelevant parameters

See: [WebIQ Widget Guide](./WEBIQ_GUIDE.md)

### 5. Database Persistence

All episodes and suggestions are stored in MySQL for:
- Historical analysis
- Pre-training new optimizers
- Transfer learning between machines
- Compliance/audit trails

See: [Database Reference](./DATABASE.md)

---

## Environment Variables

Key settings (see [Configuration](./CONFIGURATION.md) for complete list):

```bash
# Enable/disable optimization
OPTIMIZATION_ENABLED=on

# Episode timing
OPTIMIZATION_INTERVAL_SEC=60.0
OPTIMIZATION_EPISODE_DURATION_SEC=30.0
OPTIMIZATION_WARMUP_SEC=5.0

# Suggestion behavior
OPTIMIZATION_WRITE_SUGGESTIONS=on
OPTIMIZATION_COOLDOWN_SEC=120.0

# Algorithm mode
OPTIMIZATION_MODE=bayesian  # or: explore, exploit, balanced

# Target weights (override config file)
OPT_WEIGHT_THROUGHPUT=0.5
OPT_WEIGHT_ANOMALY=0.3
OPT_WEIGHT_SCRAP=0.2
```

---

## File Structure

```
insight-backend/optimization/
├── __init__.py
├── runner_loop.py          # Main background loop
├── runner.py               # Episode execution
├── bayesian.py             # Bayesian optimizer implementation
├── backend.py              # OPC UA episode backend
├── reward.py               # Reward function
├── models.py               # Data models (EpisodeResult, etc.)
├── suggestions.py          # Suggestion generation
├── target_config.py        # Dynamic target configuration
├── capabilities.py         # Parameter discovery caching
├── adaptive_methods.py     # Adaptive learning algorithms
├── database_schema.py      # MySQL schema
├── database_logger.py      # Automatic logging
├── database_integration.py # Query helpers
├── historical_pretraining.py # Pre-training from history
│
├── WebIq/                  # HMI widgets
│   ├── optimization_settings.html
│   ├── optimization_settings.ls.js
│   └── optimization_details_popup.html
│
├── documentation/          # You are here
│   ├── README.md           # This file
│   ├── CONFIGURATION.md    # All settings
│   ├── WEBIQ_GUIDE.md      # Widget usage
│   ├── ALGORITHM.md        # Technical deep dive
│   ├── DATABASE.md         # Schema and queries
│   └── TROUBLESHOOTING.md  # Common issues
│
└── tests/                  # Unit and integration tests
```

---

## Quick Reference

### API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/optimization/status` | GET | Current status (running, episodes, mode) |
| `/optimization/config` | GET | Configuration and target mappings |
| `/optimization/capabilities` | GET | Discovered parameters and limits |
| `/optimization/suggestions/pending` | GET | Pending operator suggestions |
| `/optimization/suggestions/counts` | GET | Suggestion counts by status |
| `/optimization/suggestions/{id}/accept` | POST | Accept a suggestion |
| `/optimization/suggestions/{id}/reject` | POST | Reject a suggestion |
| `/optimization/statistics` | GET | Episode statistics |
| `/optimization/episodes/recent` | GET | Recent episode history |

### OPC UA Tags

The optimizer writes to dedicated tags under `Machine1/Optimizer/`:

| Tag | Type | Description |
|-----|------|-------------|
| `OptimizationEnabled` | Boolean | Master enable/disable switch |
| `SuggestionAvailable` | Boolean | True when suggestion is pending |
| `TargetTag` | String | Parameter name to change |
| `SuggestedValue` | Double | Recommended new value |
| `Confidence` | Double | AI confidence (0.0-1.0) |
| `Severity` | String | "low", "medium", "high" |
| `EpisodeCount` | Int32 | Total episodes run |
| `BestReward` | Double | Best reward achieved |
| `AcceptCommand` | Boolean | Operator accepts (write True) |

---

## Legacy Documentation

The following files are kept for reference but their content has been consolidated into the main documentation:

| Document | Status | Content Now In |
|----------|--------|----------------|
| `ADAPTIVE_OPTIMIZATION.md` | Archived | [ALGORITHM.md](./ALGORITHM.md) |
| `DATABASE_INTEGRATION.md` | Archived | [DATABASE.md](./DATABASE.md) |
| `DYNAMIC_DISCOVERY.md` | Archived | [ALGORITHM.md](./ALGORITHM.md) |
| `HISTORICAL_TRAINING.md` | Archived | [ALGORITHM.md](./ALGORITHM.md) |
| `MULTI_WIDGET_README.md` | Archived | [WEBIQ_GUIDE.md](./WEBIQ_GUIDE.md) |
| `OPTIMIZATION_WIDGET_GUIDE.md` | Archived | [WEBIQ_GUIDE.md](./WEBIQ_GUIDE.md) |
| `OPTIMIZER_TAGS.md` | Archived | [README.md](#opc-ua-tags) |
| `FUTURE_FEATURE.md` | **Active** | Roadmap and planned features |

---

## Next Steps

1. **Operators**: Read [WebIQ Widget Guide](./WEBIQ_GUIDE.md)
2. **Admins**: Review [Configuration](./CONFIGURATION.md)
3. **Developers**: Explore [Algorithm Deep Dive](./ALGORITHM.md)
4. **DBAs**: Check [Database Reference](./DATABASE.md)
5. **Everyone**: Bookmark [Troubleshooting](./TROUBLESHOOTING.md)

---

## Version History

| Version | Date | Changes |
|---------|------|---------|
| 2.0 | 2026-01 | Dynamic targets, hidden parameters, Overview dashboard |
| 1.5 | 2025-12 | Database integration, WebIQ widgets |
| 1.0 | 2025-11 | Initial Bayesian optimization system |
