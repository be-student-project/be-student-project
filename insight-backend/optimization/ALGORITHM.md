# Algorithm Reference

Technical details of the optimization algorithms.

---

## Table of Contents

- [Overview](#overview)
- [Bayesian Optimization](#bayesian-optimization)
- [Adaptive Mode Selection](#adaptive-mode-selection)
- [Reward Function](#reward-function)
- [Parameter Discovery](#parameter-discovery)
- [Historical Pretraining](#historical-pretraining)
- [State Management](#state-management)

---

## Overview

The system uses **Adaptive Bayesian Optimization** to find optimal machine parameters. It:

1. Observes current parameters and outcomes
2. Builds a probabilistic model of the reward landscape
3. Suggests parameter changes likely to improve outcomes
4. Learns from results to refine future suggestions

### Optimization Cycle

```
┌─────────────────────────────────────────────────────────────┐
│                    OPTIMIZATION EPISODE                      │
├─────────────────────────────────────────────────────────────┤
│                                                              │
│  ┌──────────┐    ┌──────────┐    ┌──────────┐    ┌────────┐ │
│  │  WARMUP  │───▶│ OBSERVE  │───▶│ SUGGEST  │───▶│ WRITE  │ │
│  │  5 sec   │    │  30 sec  │    │          │    │        │ │
│  └──────────┘    └──────────┘    └──────────┘    └────────┘ │
│                                                              │
│  Wait for       Collect         Calculate       Apply       │
│  process to     metrics         next best       suggestion  │
│  stabilize      (throughput,    parameters      to OPC UA   │
│                  anomaly,                                    │
│                  alarms)                                     │
│                                                              │
└─────────────────────────────────────────────────────────────┘
                            │
                            ▼ (repeat after interval)
```

---

## Bayesian Optimization

### Gaussian Process Model

The optimizer maintains a Gaussian Process (GP) that models:
- **Mean function**: Expected reward for any parameter combination
- **Variance function**: Uncertainty about that expectation

```
reward(params) ~ GP(μ(params), σ²(params))
```

### Acquisition Function

Uses **Upper Confidence Bound (UCB)** to balance exploration/exploitation:

```
UCB(x) = μ(x) + κ × σ(x)
```

Where:
- `μ(x)`: Expected reward at parameters x
- `σ(x)`: Uncertainty at parameters x  
- `κ`: Exploration parameter (adjusts dynamically)

### Parameter: κ (kappa)

| Value | Behavior |
|-------|----------|
| κ = 0 | Pure exploitation (only predicted best) |
| κ = 1 | Balanced (default starting point) |
| κ = 3+ | Heavy exploration (try uncertain areas) |

---

## Adaptive Mode Selection

The system automatically adjusts exploration/exploitation based on:

### Performance Stability

```python
if recent_rewards_std < 0.05:
    # Performance plateau - explore more
    increase_kappa()
elif recent_rewards_improving:
    # Making progress - exploit current region
    decrease_kappa()
```

### Episode Count

| Episodes | Typical Mode |
|----------|--------------|
| 0-10 | Heavy exploration (κ ≈ 2.5) |
| 10-50 | Balanced (κ ≈ 1.5) |
| 50-100 | Moderate exploitation (κ ≈ 1.0) |
| 100+ | Heavy exploitation (κ ≈ 0.5) |

### Adaptive Methods

| Method | Trigger | Action |
|--------|---------|--------|
| `_adjust_exploration_rate` | Every episode | Tune κ based on progress |
| `_refit_model` | Every 10 episodes | Retrain GP on all data |
| `_prune_observations` | >500 observations | Keep most informative |

### Mode Override

Force specific behavior via environment:

```yaml
OPTIMIZATION_MODE: explore   # Always explore
OPTIMIZATION_MODE: exploit   # Always exploit  
OPTIMIZATION_MODE: balanced  # Fixed 50/50
OPTIMIZATION_MODE: bayesian  # Adaptive (default)
```

---

## Reward Function

### Multi-Objective Formula

```
R = w_t × throughput_norm
  - w_a × anomaly_penalty  
  - w_r × alarm_fraction
  - w_s × scrap_fraction
  - w_c × change_penalty
```

### Component Details

#### Throughput (Maximize)

```python
throughput_norm = (measured_rate / reference_rate)
# Capped at 1.5 to prevent gaming
```

#### Anomaly Penalty (Minimize)

```python
if anomaly_score > threshold:
    anomaly_penalty = (anomaly_score - threshold) ** 2
else:
    anomaly_penalty = 0
```

#### Alarm Fraction (Minimize)

```python
alarm_fraction = time_in_alarm / episode_duration
```

#### Scrap Fraction (Minimize)

```python
# Derived from anomaly or direct tag
scrap_fraction = samples_above_threshold / total_samples
```

#### Change Penalty (Minimize)

```python
change_penalty = mean(|suggested - baseline| / range)
# Discourages unnecessary parameter changes
```

### Default Weights

| Weight | Default | Purpose |
|--------|---------|---------|
| `w_throughput` | 1.0 | Production rate importance |
| `w_anomaly` | 2.0 | Quality/anomaly penalty |
| `w_alarm` | 2.0 | Alarm state penalty |
| `w_scrap` | 1.5 | Waste penalty |
| `w_change` | 0.25 | Conservative change bias |

### Reward Range

Typical reward values:
- **Excellent**: 0.8 - 1.0
- **Good**: 0.5 - 0.8
- **Marginal**: 0.2 - 0.5
- **Poor**: < 0.2

---

## Parameter Discovery

### OPC UA Discovery

At startup, discovers tunable parameters from OPC UA:

```
OPC UA Server
└── Objects
    └── Machine1
        └── Parameters
            ├── ChuckSpeedRPM      ← Discovered
            ├── FilmTension        ← Discovered
            ├── CuttingDelay       ← Discovered
            └── MachineRunning     ← Filtered (boolean)
```

### Discovery Process

1. **Browse**: Walk OPC UA node tree
2. **Filter**: Keep numeric, writable nodes
3. **Infer Limits**: Use EU Range, current value ±50%, or defaults
4. **Cache**: Store for `OPTIMIZATION_CACHE_TTL` seconds

### Limit Inference

If OPC UA doesn't provide explicit limits:

```python
if has_eu_range:
    min, max = eu_range.low, eu_range.high
elif current_value > 0:
    min = current_value * (1 - SAFETY_MARGIN)
    max = current_value * (1 + SAFETY_MARGIN)
else:
    min, max = 0, 100  # Default fallback
```

### Parameter Constraints

Override inferred limits in config:

```json
{
  "parameter_constraints": {
    "overrides": {
      "ChuckSpeedRPM": {"min": 80, "max": 120},
      "FilmTension": {"min": 5, "max": 25}
    }
  }
}
```

---

## Historical Pretraining

### Purpose

Bootstrap the optimizer with historical data instead of starting cold.

### Data Source

Uses `historical_episodes` table from PostgreSQL:

```sql
SELECT timestamp, parameters, metrics, reward
FROM historical_episodes
WHERE equipment = 'Machine1'
ORDER BY timestamp DESC
LIMIT 1000;
```

### Pretraining Process

```
┌────────────────────┐
│  Historical Data   │
│  (CSV/Database)    │
└─────────┬──────────┘
          │
          ▼
┌────────────────────┐
│  Feature Extract   │
│  - Parameters      │
│  - Outcomes        │
└─────────┬──────────┘
          │
          ▼
┌────────────────────┐
│  Reward Calculate  │
│  (same formula)    │
└─────────┬──────────┘
          │
          ▼
┌────────────────────┐
│  GP Model Fit      │
│  (warm start)      │
└────────────────────┘
```

### Enable Historical Pretraining

```bash
# Generate historical data
python -m training.hist_dataset --output data/historical.csv

# Train with pretraining
HISTORICAL_PRETRAIN=true python -m optimization.runner
```

### Requirements

- Minimum 100 historical episodes recommended
- Must include same parameters as live system
- Timestamps within reasonable range (< 30 days)

---

## State Management

### Persistent State

The optimizer saves state to disk:

```python
# Default path
OPTIMIZATION_STATE_PATH = /tmp/bayesian_optimizer_state.pkl
```

### State Contents

| Component | Purpose |
|-----------|---------|
| `observations` | All (params, reward) pairs seen |
| `gp_model` | Trained Gaussian Process |
| `best_params` | Best configuration found |
| `best_reward` | Highest reward achieved |
| `episode_count` | Total episodes run |
| `exploration_rate` | Current κ value |

### State Operations

```python
# Auto-save after each episode
optimizer.save_state()

# Auto-load on startup
optimizer.load_state()

# Manual reset
optimizer.reset_state()
```

### State Recovery

On crash or restart:
1. Loads previous state file
2. Validates against current parameter set
3. Resumes from last episode
4. If state invalid, starts fresh

### Clearing State

```bash
# Delete state file to start fresh
rm /tmp/bayesian_optimizer_state.pkl

# Or via API
curl -X POST http://localhost:8088/optimization/reset
```

---

## Performance Tuning

### Episode Timing

| Setting | Effect |
|---------|--------|
| Longer episodes | More stable measurements, slower learning |
| Shorter episodes | Faster learning, more noise |
| Longer warmup | Better stability, slower cycle |

**Recommended starting point:**
```yaml
OPTIMIZATION_EPISODE_DURATION_SEC: 30
OPTIMIZATION_WARMUP_SEC: 5
OPTIMIZATION_INTERVAL_SEC: 60
```

### Convergence

Typical convergence timeline:
- **Episodes 1-20**: High variance, exploration
- **Episodes 20-50**: Settling on good regions
- **Episodes 50-100**: Fine-tuning
- **Episodes 100+**: Maintenance mode

### When to Reset

Consider resetting state when:
- Process fundamentally changes
- New parameters added
- Reward function modified
- Extended downtime (> 1 week)

---

## Diagnostics

### Enable Verbose Logging

```yaml
OPTIMIZATION_LOG_LEVEL: DEBUG
```

### Log Output

```
[2024-01-15 10:30:00] Episode 42 starting
[2024-01-15 10:30:05] Warmup complete
[2024-01-15 10:30:35] Metrics: throughput=95.2, anomaly=0.3
[2024-01-15 10:30:35] Reward: 0.72 (best: 0.85)
[2024-01-15 10:30:35] κ=1.2 (balanced mode)
[2024-01-15 10:30:35] Suggestion: ChuckSpeedRPM=98.5 (Δ=+3.5)
```

### API Diagnostics

```bash
# Get detailed status
curl http://localhost:8088/optimization/status | jq .

# Get exploration state
curl http://localhost:8088/optimization/diagnostics | jq .
```
