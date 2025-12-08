# Adaptive Bayesian Optimization System

## Overview

The optimization system now features **fully adaptive learning** that eliminates hardcoded values by learning optimal configurations from actual episode data. The system continuously improves its understanding of:

- **Parameter bounds** (safe operating ranges)
- **Reward weights** (objective priorities)
- **Acquisition parameters** (exploration/exploitation balance)
- **Baseline configurations** (optimal setpoints)

## Key Features

### 1. Adaptive Parameter Bounds

**What it does:**
- Starts with safe initial bounds (10% margin from safety limits)
- Learns optimal operating ranges from successful episodes
- Expands search space around high-reward configurations
- Always respects hard safety limits

**How it works:**
```python
# Analyzes top 25% performing episodes
# Expands bounds by 15% around successful region
# Example: If best results use ChuckSpeedRPM 90-110
#          → Adaptive bounds become 82.5-117.5 (within safety limits)
```

**Configuration:**
- `bounds_expansion_factor`: 1.15 (15% expansion)
- `min_obs_for_adaptation`: 10 episodes before adapting

### 2. Adaptive Reward Weights

**What it does:**
- Automatically adjusts importance of different objectives
- Increases focus on problematic metrics (high anomalies, alarms)
- Reduces focus on well-controlled metrics
- Balances throughput vs. quality dynamically

**How it works:**
```python
# Initial weights (balanced)
{
    "throughput": 1.0,
    "anomaly": 2.0,
    "alarm": 2.0,
    "scrap": 1.5,
    "change": 0.25,
}

# After 20 episodes with high anomalies:
# → anomaly weight increases to 2.4
# → system focuses more on stability

# After anomalies are controlled:
# → anomaly weight decreases to 1.8
# → system focuses more on throughput
```

**Adaptation rules:**
- High anomaly (>0.7): Increase anomaly weight by 20%
- Low anomaly (<0.3): Decrease anomaly weight by 10%
- High alarms (>15%): Increase alarm weight by 20%
- Low alarms (<5%): Decrease alarm weight by 10%
- Low throughput (<80% of best): Increase throughput weight by 15%

### 3. Adaptive Acquisition Parameters

**What it does:**
- Adjusts exploration/exploitation balance automatically
- Increases exploration when stuck (convergence plateau)
- Increases exploitation when making good progress
- Uses Expected Improvement (EI) with adaptive xi parameter

**How it works:**
```python
# Stuck (no improvement for 10 episodes):
# → xi increases: 0.01 → 0.015 → 0.022 (more exploration)

# Good progress (consistent improvement):
# → xi decreases: 0.01 → 0.008 → 0.006 (more exploitation)
```

**States:**
- `initializing`: < 10 observations, random sampling
- `learning`: Active adaptation, normal progress
- `exploring_plateau`: Stuck, increased exploration
- `converged`: Stable performance achieved

### 4. Learned Baseline Discovery

**What it does:**
- Discovers optimal baseline from historical best results
- Replaces hardcoded DEFAULT_BASELINE_SETPOINTS
- Updates automatically as better configs are found

**Access:**
```python
optimizer.get_learned_baseline()
# Returns: {"ChuckSpeedRPM": 105.3, "AxisInfeedNip": 62.5, ...}
```

## Usage

### Creating an Adaptive Optimizer

```python
from optimization import create_bayesian_optimizer, infer_bounds_from_safety_limits

# Define safety limits (hard constraints)
safety_limits = {
    "ChuckSpeedRPM": {"min": 50.0, "max": 200.0},
    "AxisInfeedNip": {"min": 20.0, "max": 100.0},
    "AxisSeparationNip": {"min": 20.0, "max": 100.0},
    "AxisWindingBelt": {"min": 20.0, "max": 100.0},
}

# Infer initial bounds (10% margin from limits)
bounds = infer_bounds_from_safety_limits(safety_limits, margin_factor=0.9)
# Result: ChuckSpeedRPM: (59.0, 191.0), etc.

# Create adaptive optimizer
optimizer = create_bayesian_optimizer(
    parameter_bounds=bounds,
    acq_func="EI",  # Expected Improvement
    n_initial_points=5,  # Random exploration before GP
    state_path="/data/optimizer_state.pkl",
    adaptive_bounds=True,  # Learn bounds from data
    adaptive_acq_params=True,  # Adapt exploration
    adaptive_reward_weights=True,  # Learn objective weights
    bounds_expansion_factor=1.15,  # 15% expansion
)
```

### Running Episodes

```python
# Get next setpoints to try
setpoints = optimizer.ask()

# Run episode
result = run_episode(setpoints)

# Report result (triggers adaptation)
optimizer.tell_episode(result)  # Automatically adapts bounds, weights, params
```

### Monitoring Adaptation

```python
# Get convergence info with adaptive status
info = optimizer.get_convergence_info()
print(f"Status: {info['adaptive_status']}")
print(f"Adaptive bounds: {info['adaptive_bounds']}")
print(f"Reward weights: {info['reward_weights']}")
print(f"Acquisition params: {info['acq_params']}")

# Get learned insights
operating_ranges = optimizer.get_safe_operating_range()
# Returns: {
#   "ChuckSpeedRPM": {
#     "min": 85.2, "max": 115.8, "mean": 100.5, "std": 8.3,
#     "safe_min": 82.5, "safe_max": 117.5
#   },
#   ...
# }

metric_stats = optimizer.get_metric_statistics()
# Returns: {
#   "throughput": {"mean": 95.3, "std": 5.2, "best": 108.7},
#   "anomaly_score": {"mean": 0.35, "std": 0.12, "best": 0.18},
#   ...
# }

# Get learned baseline
baseline = optimizer.get_learned_baseline()
# Returns: {"ChuckSpeedRPM": 105.3, ...}
```

### State Persistence

```python
# Automatically saves state every 5 episodes
# State includes:
# - All observations
# - Episode history
# - Adaptive bounds
# - Reward weights
# - Acquisition parameters
# - Best configuration found

# Manual save
optimizer.save_state()

# Load previous state (automatically done if state_path exists)
optimizer.load_state()
```

## Environment Configuration

```bash
# Enable optimization
OPTIMIZATION_ENABLED=on

# Run episode every 60 seconds
OPTIMIZATION_INTERVAL_SEC=60.0

# Episode duration
OPTIMIZATION_EPISODE_DURATION_SEC=30.0

# Warmup before measuring
OPTIMIZATION_WARMUP_SEC=5.0

# Mode: bayesian (adaptive), explore, exploit, balanced
OPTIMIZATION_MODE=bayesian

# Write suggestions to HMI
OPTIMIZATION_WRITE_SUGGESTIONS=on

# Cooldown between suggestions
OPTIMIZATION_COOLDOWN_SEC=120.0

# State persistence path
OPTIMIZATION_STATE_PATH=/data/bayesian_optimizer_state.pkl
```

## Benefits Over Hardcoded System

### Before (Hardcoded)
```python
# Fixed bounds - never adapt
DEFAULT_PARAMETER_BOUNDS = {
    "Recipe.LineSpeed": (80.0, 120.0),  # Wrong parameter names!
    "Recipe.Tension": (30.0, 60.0),
}

# Fixed reward weights
w_thr = 1.0
w_anom = 2.0  # Never changes even if anomalies are low

# Fixed acquisition
xi = 0.01  # Never adapts to situation
```

### After (Adaptive)
```python
# Bounds learned from top performers
adaptive_bounds = {
    "ChuckSpeedRPM": (92.0, 118.0),  # Narrows to successful range
}

# Weights adapt to current needs
reward_weights = {
    "throughput": 1.15,  # Increased (throughput is low)
    "anomaly": 1.8,  # Decreased (anomalies controlled)
}

# Exploration adapts to progress
xi = 0.022  # Increased (stuck on plateau)
```

## Advanced Features

### Custom Adaptation Rules

```python
# Extend adaptive_methods.py to add custom rules
def adapt_reward_weights(episodes, current_weights):
    # Add your domain-specific logic
    if specific_condition:
        current_weights["custom_metric"] = new_value
    return current_weights
```

### Multi-Objective Optimization

```python
# System automatically balances multiple objectives
# based on observed trade-offs
# - High throughput vs. low anomalies
# - Speed vs. stability
# - Performance vs. conservatism
```

### Transfer Learning

```python
# Save state from one machine
optimizer1.save_state("machine1_state.pkl")

# Load as starting point for similar machine
optimizer2.load_state("machine1_state.pkl")
# Continues learning from machine1's experience
```

## Monitoring & Debugging

### Log Messages

```
INFO: Initialized adaptive Bayesian optimizer with 4 parameters
INFO: Initial bounds: {'ChuckSpeedRPM': (59.0, 191.0), ...}
INFO: Adaptive features enabled: bounds=True, acq_params=True, reward_weights=True

INFO: Adapted bounds for ChuckSpeedRPM: (59.0, 191.0) -> (92.0, 118.0)
INFO: Adapted reward weight 'anomaly': 2.000 -> 1.800
INFO: Increased exploitation: xi 0.0100 -> 0.0080 (good progress)

INFO: Saved adaptive optimizer state to /data/optimizer_state.pkl
DEBUG: Saved state includes 45 episodes, adaptive bounds: {...}
```

### API Endpoints (if integrated)

```python
GET /api/optimization/status
{
    "adaptive_status": "learning",
    "n_episodes": 45,
    "best_reward": 12.34,
    "adaptive_bounds": {...},
    "reward_weights": {...},
    "learned_baseline": {...}
}

GET /api/optimization/insights
{
    "safe_operating_ranges": {...},
    "metric_statistics": {...},
    "convergence_info": {...}
}
```

## Best Practices

1. **Start Conservative**: Use 10% margin from safety limits initially
2. **Monitor Adaptation**: Check logs for unreasonable adaptations
3. **Persist State**: Always set `state_path` for continuous learning
4. **Review Periodically**: Check learned bounds/weights make sense
5. **Multiple Machines**: Use separate state files per machine type
6. **Backup State**: Periodically backup `.pkl` state files

## Troubleshooting

### Issue: Bounds keep expanding
**Solution**: Check `bounds_expansion_factor` (reduce from 1.15 to 1.10)

### Issue: Weights oscillating
**Solution**: Increase `min_obs_for_adaptation` for more stable adaptation

### Issue: Stuck in local optimum
**Solution**: System should auto-increase exploration. If not, check acquisition params in logs.

### Issue: Unrealistic learned baseline
**Solution**: Check episode rewards - may need to adjust reward function

## Future Enhancements

- [ ] Adaptive n_initial_points based on parameter count
- [ ] Automatic safety limit inference from historical data
- [ ] Multi-fidelity optimization (cheap simulations + expensive real tests)
- [ ] Contextual optimization (different modes for different products)
- [ ] Ensemble of GP models for robustness
