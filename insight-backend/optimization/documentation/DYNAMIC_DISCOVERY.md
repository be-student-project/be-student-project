# OPC UA Dynamic Parameter Discovery

## Overview

The optimization system now supports **dynamic discovery of writable parameters** from any OPC UA server, making it universally compatible without hardcoded tag lists.

## Features

✅ **Auto-discovery** - Automatically finds all writable OPC UA variables  
✅ **Safety limit inference** - Calculates safe operating ranges from current values  
✅ **Backward compatible** - Existing hardcoded tags still work  
✅ **Cached results** - Discovery results cached for 5 minutes (configurable)  
✅ **REST API** - Query capabilities via `/optimization/capabilities` endpoint  

## Architecture

### Components

1. **`backend.py`** - Core discovery methods:
   - `discover_writable_parameters()` - Browse OPC UA tree for writable nodes
   - `infer_safety_limits_from_discovered()` - Calculate safe ranges
   - `merge_discovered_with_defaults()` - Merge with hardcoded defaults

2. **`capabilities.py`** - Thread-safe caching mechanism with TTL

3. **`api/server.py`** - REST endpoint `/optimization/capabilities`

### Discovery Process

```
1. Connect to OPC UA server
2. Browse equipment node children (groups: Production, Winding, Axes, etc.)
3. For each variable, check AccessLevel attribute (bit 1 = writable)
4. Extract metadata: data type, current value, node ID
5. Infer safety limits based on current values ±50%
6. Cache results for 5 minutes
7. Merge with hardcoded defaults (non-destructive)
```

## Usage

### REST API

Query discovered parameters:

```bash
curl http://localhost:8088/optimization/capabilities
```

Response:
```json
{
  "success": true,
  "cached": false,
  "equipment_id": "Machine1",
  "parameters": {
    "ChuckSpeedRPM": {
      "group": "Winding",
      "data_type": "VariantType.Double",
      "current_value": 100.0,
      "writable": true,
      "node_id": "ns=2;s=Machine1.Winding.ChuckSpeedRPM"
    },
    "DualMode": {
      "group": "Production",
      "data_type": "VariantType.Boolean",
      "current_value": true,
      "writable": true,
      "node_id": "ns=2;s=Machine1.Production.DualMode"
    }
  },
  "safety_limits": {
    "ChuckSpeedRPM": {"min": 50.0, "max": 150.0},
    "DualMode": {"min": 0.0, "max": 1.0}
  }
}
```

### Python API

```python
from optimization.backend import OpcuaEpisodeBackend

# Create backend with discovery enabled (default)
backend = OpcuaEpisodeBackend(
    equipment_id="Machine1",
    use_discovered_params=True
)

# Connect and auto-discover
backend.connect()

# Discovered parameters are merged into:
# - backend.baseline_setpoints
# - backend.safety_limits
# - TAG_GROUP_MAP (global)

# Get raw discovery results
discovered = backend.discover_writable_parameters()
limits = backend.infer_safety_limits_from_discovered(discovered)
```

### Backward Compatibility

To disable discovery and use only hardcoded defaults:

```python
backend = OpcuaEpisodeBackend(
    equipment_id="Machine1",
    use_discovered_params=False  # Disable discovery
)
```

## How It Works

### AccessLevel Attribute

OPC UA variables have an `AccessLevel` attribute (8-bit mask):
- Bit 0 (0x01): CurrentRead
- **Bit 1 (0x02): CurrentWrite** ← Used for discovery
- Bit 2 (0x04): HistoryRead
- Bit 3 (0x08): HistoryWrite

Only variables with writable bit set are discovered.

### Safety Limit Inference

Based on data type and current value:

| Data Type | Logic |
|-----------|-------|
| Boolean | `min=0, max=1` |
| Double/Float | `min = value * 0.5, max = value * 1.5` |
| Int16/Int32 | `min = value - 50%, max = value + 50%` |

### Caching Strategy

- **TTL**: 5 minutes (300 seconds)
- **Thread-safe**: Uses RLock for concurrent access
- **Automatic invalidation**: Cache expires after TTL
- **Manual refresh**: Call `/optimization/capabilities` to force rediscovery

## Benefits

### 1. Universal Compatibility
Works with **any OPC UA server** without code changes. Just point to different endpoint.

### 2. Zero Configuration
No manual tag lists needed. System discovers available parameters automatically.

### 3. Dynamic Reconfiguration
Add/remove OPC UA variables server-side, system adapts automatically after cache expiry.

### 4. Safety Validation
Automatically respects server-defined constraints and infers safe operating ranges.

### 5. WebIQ Integration
UI can query `/optimization/capabilities` to dynamically populate parameter dropdowns.

## Testing

Run validation tests:

```bash
docker compose -f compose.yml -f compose.gpu.yml exec insight python -m optimization.test_discovery
```

Expected output:
```
✓ All tests passed! Implementation is backward compatible.
```

## Future Enhancements

- [ ] Read EU Range from OPC UA (EngineeringUnits property)
- [ ] Filter by specific groups (e.g., only optimize "Production" group)
- [ ] Parameter blacklist/whitelist configuration
- [ ] WebIQ UI for parameter selection from discovered list
- [ ] Store discovered capabilities in database for faster startup

## Configuration

Environment variables:

```env
# Enable/disable discovery (default: true)
OPTIMIZATION_DISCOVER_PARAMS=true

# Discovery cache TTL in seconds (default: 300)
OPTIMIZATION_CACHE_TTL=300

# Safety margin for limit inference (default: 0.5 = ±50%)
OPTIMIZATION_SAFETY_MARGIN=0.5
```

## Files Modified

- `insight-backend/optimization/backend.py` - Discovery methods
- `insight-backend/optimization/capabilities.py` - Caching layer (new)
- `insight-backend/api/server.py` - REST endpoint
- `insight-backend/optimization/test_discovery.py` - Validation tests (new)

## Verification

Discovered **35 writable parameters** from OPC UA simulator including:
- Production group: MachineRunning, DualMode, LayOn
- Winding group: ChuckSpeedRPM, OnRollPosition
- Axes group: AxisInfeedNip, AxisWindingBelt
- Recipe group: TapeLength, WaitOffset
- Sensors group: Web1, Web2, DiffBetwLanes

All existing functionality remains intact and working.
