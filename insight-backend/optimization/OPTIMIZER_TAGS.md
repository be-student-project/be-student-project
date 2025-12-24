# Optimizer OPC UA Tags

## Overview

The optimization system now writes to dedicated **`Optimizer`** tags instead of sharing the `Advisor` tags. This prevents conflicts and provides additional optimization-specific information.

## Tag Structure

```
Objects/
  Machines/
    Machine1/
      Advisor/              # Used by anomaly detection LLM advisor
        SuggestionAvailable
        TargetTag
        TargetID
        SuggestedValue
        SuggestionMessage
        AcceptCommand
      
      Optimizer/            # Used by Bayesian optimization system
        OptimizationEnabled      (Boolean) - Enable/disable optimization
        SuggestionAvailable      (Boolean) - Whether suggestion is available
        TargetTag                (String)  - Parameter name to change
        TargetID                 (Int16)   - Numeric tag ID
        SuggestedValue           (Double)  - Recommended new value
        SuggestionMessage        (String)  - Human-readable explanation
        Confidence               (Double)  - Confidence score (0.0-1.0)
        Severity                 (String)  - "none", "low", "medium", "high"
        EpisodeCount             (Int32)   - Total episodes run
        BestReward               (Double)  - Best reward achieved so far
        AcceptCommand            (Boolean) - Operator accepts suggestion
```
Maybe combine many tags to one string.

## Key Tags

### **OptimizationEnabled** (NEW)
- **Type**: Boolean
- **Writable**: Yes
- **Purpose**: Master switch to enable/disable optimization episodes
- **Default**: `True`
- **Usage**: 
  - Set to `False` to pause optimization without stopping the service
  - Set to `True` to resume optimization
  - Checked before every episode

### **Confidence** (NEW)
- **Type**: Double (0.0 - 1.0)
- **Purpose**: Learned confidence from historical success rate
- **Calculation**: `0.3 + (success_rate * 0.6)`
- **Example**: 0.78 = 70% success rate for similar past changes

### **Severity** (NEW)
- **Type**: String
- **Values**: "none", "low", "medium", "high"
- **Purpose**: Indicates urgency of the suggestion
- **Adaptive**: Computed from learned thresholds based on metrics

### **EpisodeCount** (NEW)
- **Type**: Int32
- **Purpose**: Shows how many optimization episodes have been run
- **Usage**: Helps operator understand system maturity
- **Example**: 0-9 = exploration phase, 10+ = adaptive learning active

### **BestReward** (NEW)
- **Type**: Double
- **Purpose**: Tracks best reward/performance achieved
- **Usage**: Shows optimization progress over time
- **Increases**: As system finds better configurations

## Usage Flow

### 1. Enable/Disable Optimization
```
Write: Machine1.Optimizer.OptimizationEnabled = False  → Pauses optimization
Write: Machine1.Optimizer.OptimizationEnabled = True   → Resumes optimization
```

### 2. Receive Suggestion
System writes after each episode (with cooldown):
```
Machine1.Optimizer.SuggestionAvailable = True
Machine1.Optimizer.TargetTag = "ChuckSpeedRPM"
Machine1.Optimizer.TargetID = 110
Machine1.Optimizer.SuggestedValue = 94.8
Machine1.Optimizer.SuggestionMessage = "High anomaly score (0.67). Reduce speed by 12%."
Machine1.Optimizer.Confidence = 0.78
Machine1.Optimizer.Severity = "medium"
Machine1.Optimizer.EpisodeCount = 23
Machine1.Optimizer.BestReward = 0.891
```

### 3. Accept Suggestion
```
Write: Machine1.Optimizer.AcceptCommand = True
→ Simulator applies the suggested value to ChuckSpeedRPM
→ Optimizer tags are cleared (SuggestionAvailable = False)
```

## Integration with HMI

### Display Elements
1. **Enable Switch**: Bind to `OptimizationEnabled`
2. **Status Indicator**: Show `EpisodeCount` and `BestReward`
3. **Suggestion Panel**: 
   - Title: `TargetTag`
   - Value: `SuggestedValue`
   - Message: `SuggestionMessage`
   - Confidence bar: `Confidence * 100`%
   - Severity badge: Color based on `Severity`
4. **Accept Button**: Writes `True` to `AcceptCommand`

### Example HMI Logic (Pseudo-code)
```
if Optimizer.SuggestionAvailable:
    show_suggestion_panel()
    display_message(Optimizer.SuggestionMessage)
    display_confidence_bar(Optimizer.Confidence)
    display_severity_badge(Optimizer.Severity)
    
    if operator_clicks_accept():
        write(Optimizer.AcceptCommand, True)
```

## Benefits Over Shared Advisor Tags

1. **No Conflicts**: Advisor and Optimizer can operate independently
2. **More Context**: Confidence, severity, episode count provide better insight
3. **Control**: `OptimizationEnabled` allows easy on/off without service restart
4. **Visibility**: `EpisodeCount` and `BestReward` show optimization progress
5. **Safety**: Can disable optimization while keeping anomaly detection active

## Configuration

### Environment Variables
```bash
# Enable/disable optimization system
OPTIMIZATION_ENABLED=on

# Enable/disable writing suggestions to OPC UA
OPTIMIZATION_WRITE_SUGGESTIONS=on

# Cooldown between suggestions (seconds)
OPTIMIZATION_COOLDOWN_SEC=120
```

### Runtime Control
The `OptimizationEnabled` OPC UA tag provides runtime control without environment changes or restarts.

## Logs to Monitor

```
INFO: Discovered Optimizer nodes for Machine1
INFO: Wrote optimization suggestion for Machine1: ChuckSpeedRPM -> 94.80 (confidence=0.78, severity=medium, episode=23)
INFO: Optimizer applied ChuckSpeedRPM=94.8
DEBUG: Optimization disabled via OptimizationEnabled flag, skipping episode
```
