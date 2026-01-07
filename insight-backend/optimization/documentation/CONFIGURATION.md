# Configuration Reference

Complete reference for all optimization system settings.

---

## Table of Contents

- [Environment Variables](#environment-variables)
- [Configuration File](#configuration-file-optimizationconfigjson)
- [Optimization Targets](#optimization-targets)
- [Hidden Parameters](#hidden-parameters)
- [Reward Weights](#reward-weights)
- [Runtime Configuration](#runtime-configuration)

---

## Environment Variables

Set these in `compose.yml` or your deployment environment.

### Core Settings

| Variable | Default | Description |
|----------|---------|-------------|
| `OPTIMIZATION_ENABLED` | `off` | Master enable switch (`on`/`off`) |
| `OPTIMIZATION_MODE` | `bayesian` | Algorithm mode (see below) |
| `OPTIMIZATION_INTERVAL_SEC` | `60.0` | Seconds between episodes |
| `OPTIMIZATION_EPISODE_DURATION_SEC` | `30.0` | Episode measurement window |
| `OPTIMIZATION_WARMUP_SEC` | `5.0` | Warmup before measuring |

### Optimization Modes

| Mode | Description |
|------|-------------|
| `bayesian` | **Recommended**. Adaptive Bayesian optimization with Gaussian Process |
| `explore` | Pure exploration, tries diverse parameter combinations |
| `exploit` | Exploitation only, refines known good configurations |
| `balanced` | 50/50 mix of exploration and exploitation |

### Suggestion Settings

| Variable | Default | Description |
|----------|---------|-------------|
| `OPTIMIZATION_WRITE_SUGGESTIONS` | `on` | Write suggestions to OPC UA |
| `OPTIMIZATION_COOLDOWN_SEC` | `120.0` | Minimum seconds between suggestions |

### Target Weight Overrides

Override weights from config file via environment:

| Variable | Default | Description |
|----------|---------|-------------|
| `OPT_WEIGHT_THROUGHPUT` | `0.5` | Weight for throughput goal |
| `OPT_WEIGHT_ANOMALY` | `0.3` | Weight for anomaly score goal |
| `OPT_WEIGHT_SCRAP` | `0.2` | Weight for scrap rate goal |

### State Persistence

| Variable | Default | Description |
|----------|---------|-------------|
| `OPTIMIZATION_STATE_PATH` | `/tmp/bayesian_optimizer_state.pkl` | Path to save/load optimizer state |
| `OPTIMIZATION_CONFIG_PATH` | `/app/optimization_config.json` | Path to config file |

### Discovery Settings

| Variable | Default | Description |
|----------|---------|-------------|
| `OPTIMIZATION_DISCOVER_PARAMS` | `true` | Enable OPC UA parameter discovery |
| `OPTIMIZATION_CACHE_TTL` | `300` | Discovery cache TTL in seconds |
| `OPTIMIZATION_SAFETY_MARGIN` | `0.5` | Safety limit inference margin (±50%) |

---

## Configuration File (optimization_config.json)

Location: `shared/optimization_config.json` (mounted to `/app/optimization_config.json`)

### Full Example

```json
{
  "_file_description": "AI optimization system configuration",
  
  "hidden_parameters": {
    "_description": "Parameters hidden from operator view",
    "tags": [
      "MachineRunning",
      "AlarmsActive",
      "SystemTagCurrentScreenId"
    ]
  },
  
  "optimization_targets": {
    "targets": {
      "throughput": {
        "enabled": true,
        "weight": 0.5,
        "source_tag": "BagCount",
        "source_type": "counter",
        "calculation": "delta_per_minute",
        "reference_value": 100.0,
        "direction": "maximize"
      },
      "anomaly_score": {
        "enabled": true,
        "weight": 0.3,
        "source_tag": "_anomaly_engine",
        "source_type": "computed",
        "calculation": "average",
        "threshold": 1.0,
        "direction": "minimize"
      },
      "scrap_rate": {
        "enabled": true,
        "weight": 0.2,
        "source_tag": "_derived_from_anomaly",
        "source_type": "computed",
        "calculation": "threshold_fraction",
        "threshold": 1.0,
        "direction": "minimize"
      }
    },
    "custom_targets": {
      "quality_index": {
        "enabled": false,
        "weight": 0.0,
        "source_tag": "QualitySensor",
        "source_type": "gauge",
        "calculation": "average",
        "reference_value": 100.0,
        "direction": "maximize"
      }
    }
  },
  
  "reward_weights": {
    "w_throughput": 1.0,
    "w_anomaly": 2.0,
    "w_alarm": 2.0,
    "w_scrap": 1.5,
    "w_change": 0.25
  },
  
  "parameter_constraints": {
    "overrides": {
      "ChuckSpeedRPM": {"min": 80, "max": 120}
    }
  }
}
```

> **Note**: Fields starting with `_` are comments and ignored by the parser.

---

## Optimization Targets

Map any OPC UA tag as an optimization goal.

### Target Properties

| Property | Type | Description |
|----------|------|-------------|
| `enabled` | boolean | Whether this target is active |
| `weight` | number | Importance (0-1, all should sum to 1.0) |
| `source_tag` | string | OPC UA tag name or special value |
| `source_type` | string | How to interpret the tag |
| `calculation` | string | How to compute the metric |
| `reference_value` | number | Expected normal value (for normalization) |
| `threshold` | number | Threshold for threshold_fraction calculation |
| `direction` | string | `maximize` or `minimize` |

### Source Types

| Type | Description | Example Tags |
|------|-------------|--------------|
| `counter` | Increments over time | BagCount, ProductionTotal |
| `gauge` | Instant measurement | Temperature, Speed, Pressure |
| `boolean` | On/off state | MachineRunning, AlarmsActive |
| `computed` | Internal calculated value | `_anomaly_engine` |

### Calculation Methods

| Method | Description | Use With |
|--------|-------------|----------|
| `delta_per_minute` | (final - initial) / minutes | counter |
| `average` | Mean of all samples | gauge |
| `last_value` | Final sample value | gauge |
| `max` | Maximum observed | gauge |
| `min` | Minimum observed | gauge |
| `fraction_nonzero` | % samples > 0 | boolean |
| `threshold_fraction` | % samples > threshold | gauge |

### Special Source Tags

| Tag | Description |
|-----|-------------|
| `_anomaly_engine` | ML anomaly detection score from LSTM autoencoder |
| `_derived_from_anomaly` | Scrap rate estimated from anomaly threshold |

### Single-Target Mode

To optimize for ONE goal only:

```json
"throughput": { "enabled": true, "weight": 1.0, ... },
"anomaly_score": { "enabled": false, "weight": 0.0, ... },
"scrap_rate": { "enabled": false, "weight": 0.0, ... }
```

### Adding Custom Targets

1. Add to `custom_targets` section
2. Set `enabled: true` and `weight > 0`
3. Ensure tag exists in OPC UA
4. Restart insight container

```json
"custom_targets": {
  "my_quality_metric": {
    "enabled": true,
    "weight": 0.3,
    "source_tag": "QualityScore",
    "source_type": "gauge",
    "calculation": "average",
    "reference_value": 85.0,
    "direction": "maximize"
  }
}
```

---

## Hidden Parameters

Control which parameters operators can see.

### Admin-Level Hidden (Config File)

Parameters in `hidden_parameters.tags` are hidden from ALL operators and cannot be unhidden via UI.

```json
"hidden_parameters": {
  "tags": [
    "MachineRunning",
    "MasterProdPhaseError",
    "AlarmsActive",
    "SystemTagCurrentScreenId"
  ]
}
```

**Use for**: System tags, internal counters, diagnostic values that should never be adjusted.

### Operator-Level Hidden (localStorage)

Operators can hide additional parameters via the WebIQ UI. These are stored in browser localStorage per equipment:

```
localStorage key: opt_hidden_params_Machine1
```

**Use for**: Parameters the specific operator doesn't need to see.

### Managing Hidden Parameters

1. **Admin adds**: Edit config file, restart container
2. **Operator hides**: Click eye button on parameter card
3. **Operator unhides**: Click "Hidden (X)" button, click parameter to restore
4. **Clear all operator hidden**: Click "Clear" in hidden params popup

---

## Reward Weights

Internal weights for the reward function formula.

### Formula

```
reward = w_throughput × throughput_normalized
       - w_anomaly × anomaly_penalty
       - w_alarm × alarm_fraction
       - w_scrap × scrap_fraction
       - w_change × setpoint_deviation
```

### Weight Descriptions

| Weight | Default | Description |
|--------|---------|-------------|
| `w_throughput` | 1.0 | Multiplier for throughput contribution |
| `w_anomaly` | 2.0 | Penalty multiplier for anomaly score |
| `w_alarm` | 2.0 | Penalty multiplier for alarm conditions |
| `w_scrap` | 1.5 | Penalty multiplier for scrap/waste |
| `w_change` | 0.25 | Penalty for deviating from baseline |

### Tuning Guidelines

- **Increase `w_anomaly`**: System avoids anomalies more aggressively
- **Increase `w_throughput`**: System prioritizes speed over quality
- **Increase `w_change`**: System prefers conservative changes
- **Decrease `w_alarm`**: System tolerates more alarm conditions

---

## Runtime Configuration

### Via OPC UA

The `Machine1/Optimizer/OptimizationEnabled` tag provides runtime control:

```
Write True  → Enable optimization
Write False → Pause optimization (keeps state)
```

### Via API

```bash
# Check current config
curl http://localhost:8088/optimization/config

# Check status
curl http://localhost:8088/optimization/status
```

### Reloading Config

The config file is reloaded on each API call to `/optimization/config`. For other changes:

```bash
# Restart to pick up environment variable changes
docker compose restart insight
```

---

## Validation

### Check Configuration

```bash
# Verify config loads correctly
curl http://localhost:8088/optimization/config | jq .

# Expected: targets, weights, hidden_parameters populated
```

### Common Issues

| Issue | Solution |
|-------|----------|
| Targets not loading | Check JSON syntax, ensure no trailing commas |
| ENV override not working | Restart container after changing compose.yml |
| Hidden params not hiding | Check tag names match exactly (case-sensitive) |
| Custom target not working | Verify OPC UA tag exists and is readable |

---

## Docker Compose Example

```yaml
services:
  insight:
    environment:
      # Enable optimization
      - OPTIMIZATION_ENABLED=on
      - OPTIMIZATION_MODE=bayesian
      
      # Timing
      - OPTIMIZATION_INTERVAL_SEC=60.0
      - OPTIMIZATION_EPISODE_DURATION_SEC=30.0
      
      # Suggestions
      - OPTIMIZATION_WRITE_SUGGESTIONS=on
      - OPTIMIZATION_COOLDOWN_SEC=120.0
      
      # Target weight overrides (optional)
      - OPT_WEIGHT_THROUGHPUT=0.5
      - OPT_WEIGHT_ANOMALY=0.3
      - OPT_WEIGHT_SCRAP=0.2
      
      # State persistence
      - OPTIMIZATION_STATE_PATH=/data/optimizer_state.pkl
      
    volumes:
      # Mount config file
      - ./shared/optimization_config.json:/app/optimization_config.json:ro
      # Persist optimizer state
      - optimization_data:/data

volumes:
  optimization_data:
```
