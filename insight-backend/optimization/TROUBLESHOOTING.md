# Troubleshooting Guide

Common issues and solutions for the optimization system.

---

## Table of Contents

- [Quick Diagnostics](#quick-diagnostics)
- [Backend Issues](#backend-issues)
- [OPC UA Issues](#opc-ua-issues)
- [WebIQ Widget Issues](#webiq-widget-issues)
- [Database Issues](#database-issues)
- [Performance Issues](#performance-issues)
- [Algorithm Issues](#algorithm-issues)

---

## Quick Diagnostics

### Health Check Commands

```bash
# Backend health
curl http://localhost:8088/health

# Optimization status
curl http://localhost:8088/optimization/status | jq .

# Config loaded correctly
curl http://localhost:8088/optimization/config | jq .

# Container logs
docker compose logs insight --tail=100
```

### Status Indicators

| Status | Meaning | Action |
|--------|---------|--------|
| `optimization_enabled: true` | System active | Normal |
| `optimization_enabled: false` | System paused | Check ENV or OPC UA tag |
| `connected: false` | Backend down | Check container, logs |
| `episode_count: 0` | Never ran | Check timing settings |

---

## Backend Issues

### Container Won't Start

**Symptoms**: Container exits immediately or restarts repeatedly

**Check logs**:
```bash
docker compose logs insight
```

**Common causes**:

| Error | Cause | Solution |
|-------|-------|----------|
| `ModuleNotFoundError` | Missing dependency | Rebuild image |
| `Address already in use` | Port conflict | Change port or stop conflict |
| `Connection refused` to DB | Database not ready | Check TimescaleDB is running |
| `FileNotFoundError: config` | Missing config file | Check volume mount |

**Fix missing config**:
```bash
# Ensure config exists
ls shared/optimization_config.json

# Check mount in compose.yml
volumes:
  - ./shared/optimization_config.json:/app/optimization_config.json:ro
```

### API Returns 500 Error

**Check detailed error**:
```bash
curl -v http://localhost:8088/optimization/status
docker compose logs insight | grep -i error
```

**Common causes**:
- Database connection lost
- OPC UA server unreachable
- Invalid config JSON

### Backend Memory Usage High

**Symptoms**: Container using excessive RAM, OOM kills

**Solutions**:
1. Enable state pruning:
   ```yaml
   OPTIMIZATION_MAX_OBSERVATIONS: 500
   ```
2. Reduce logging verbosity:
   ```yaml
   OPTIMIZATION_LOG_LEVEL: WARNING
   ```
3. Increase container memory limit

---

## OPC UA Issues

### Cannot Connect to OPC UA Server

**Symptoms**: `OPC UA connection failed` in logs

**Verify server**:
```bash
# Test from container
docker compose exec insight python -c "
from opcua import Client
c = Client('opc.tcp://simulator:4840')
c.connect()
print('Connected!')
c.disconnect()
"
```

**Common causes**:

| Cause | Solution |
|-------|----------|
| Wrong URL | Check `OPCUA_SERVER_URL` |
| Firewall blocking | Open port 4840 |
| Server not running | Start simulator or PLC |
| Authentication required | Add credentials to connection |

### Parameters Not Discovered

**Symptoms**: Empty parameter list, `discovered_params: []`

**Check discovery**:
```bash
curl http://localhost:8088/optimization/capabilities | jq .discovered_parameters
```

**Common causes**:
- Wrong equipment path in OPC UA
- Parameters not writable
- Discovery disabled

**Enable discovery**:
```yaml
OPTIMIZATION_DISCOVER_PARAMS: "true"
```

**Manual parameter spec** (fallback):
```json
{
  "parameter_constraints": {
    "overrides": {
      "ChuckSpeedRPM": {"min": 80, "max": 120}
    }
  }
}
```

### Suggestions Not Writing to OPC UA

**Symptoms**: Suggestions appear but values don't change

**Check write permission**:
```bash
# Test manual write
docker compose exec insight python -c "
from opcua import Client
c = Client('opc.tcp://simulator:4840')
c.connect()
node = c.get_node('ns=2;s=Machine1.Parameters.ChuckSpeedRPM')
node.set_value(100.0)
c.disconnect()
"
```

**Common causes**:
- Node not writable in OPC UA
- Write disabled: `OPTIMIZATION_WRITE_SUGGESTIONS=off`
- Cooldown active (wait 2 minutes)

---

## WebIQ Widget Issues

### Widget Shows "Offline"

**Check backend**:
```bash
curl http://localhost:8088/health
```

**Check CORS** (browser console):
```
Access-Control-Allow-Origin error
```

**Fix CORS**:
```python
# server.py - ensure CORS middleware configured
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
```

**Check network path**:
- WebIQ server can reach backend port 8088
- No proxy blocking API calls

### No Parameters Displayed

**Verify data**:
```bash
curl "http://localhost:8088/optimization/status?equipment=Machine1" | jq .current_params
```

**Common causes**:
- Wrong equipment name in `data-options`
- All parameters hidden
- Discovery returned empty

**Check equipment name** (case-sensitive):
```html
<!-- Correct -->
data-options='{"equipment": "Machine1"}'

<!-- Wrong -->
data-options='{"equipment": "machine1"}'
```

### OPT Badge Not Showing

**Symptoms**: Suggestions exist but no red badge

**Verify suggestions**:
```bash
curl "http://localhost:8088/optimization/status" | jq .suggested_params
```

**Common causes**:
- No suggestions calculated yet
- Suggestion same as current value
- CSS styling issue

### Hide Button Not Clickable

**Check CSS**:
```css
.hide-param-btn {
  opacity: 1;           /* Must be visible */
  pointer-events: auto; /* Must be clickable */
  z-index: 10;          /* Above other elements */
}
```

**Check for overlapping elements** using browser DevTools.

### Hidden Params Not Persisting

**Check localStorage**:
```javascript
// In browser console
localStorage.getItem('opt_hidden_params_Machine1')
```

**Clear and retry**:
```javascript
localStorage.removeItem('opt_hidden_params_Machine1')
location.reload()
```

---

## Database Issues

### Tables Don't Exist

**Run schema creation**:
```bash
docker compose exec insight python -m optimization.database_schema
```

### Connection Timeout

**Check TimescaleDB**:
```bash
docker compose logs timescaledb
docker compose exec timescaledb pg_isready
```

**Check connection string**:
```bash
# Should return 1
docker compose exec insight python -c "
from database.connection import get_db_connection
conn = get_db_connection()
print(conn.execute('SELECT 1').fetchone())
"
```

### Slow Queries

**Add indexes**:
```sql
CREATE INDEX CONCURRENTLY idx_episodes_equip_time 
ON optimization_episodes(equipment, timestamp DESC);
```

**Check query plan**:
```sql
EXPLAIN ANALYZE SELECT * FROM optimization_episodes 
WHERE equipment = 'Machine1' ORDER BY timestamp DESC LIMIT 100;
```

---

## Performance Issues

### Episodes Running Slowly

**Check timing**:
```bash
docker compose logs insight | grep -i "episode.*completed"
```

**Reduce episode frequency**:
```yaml
OPTIMIZATION_INTERVAL_SEC: 120  # Increase from 60
```

### High CPU Usage

**Causes**:
- GP model fitting on large datasets
- Frequent API polling

**Solutions**:
1. Limit observations:
   ```yaml
   OPTIMIZATION_MAX_OBSERVATIONS: 300
   ```
2. Increase interval between episodes
3. Reduce WebIQ polling frequency

### Memory Growing Over Time

**Enable state pruning**:
```yaml
OPTIMIZATION_PRUNE_OBSERVATIONS: "true"
OPTIMIZATION_MAX_OBSERVATIONS: 500
```

**Manual state reset**:
```bash
curl -X POST http://localhost:8088/optimization/reset
```

---

## Algorithm Issues

### Reward Always Low/Negative

**Check metrics**:
```bash
curl http://localhost:8088/optimization/status | jq '.metrics'
```

**Common causes**:
- Anomaly score very high (check ML model)
- Alarm always active
- Throughput counter not incrementing

**Adjust weights**:
```yaml
# Reduce anomaly penalty if too harsh
OPT_WEIGHT_ANOMALY: 1.0  # Down from 2.0
```

### Suggestions Not Improving

**Symptoms**: Many episodes but reward not increasing

**Check exploration**:
```bash
curl http://localhost:8088/optimization/status | jq '.exploration_rate'
```

**If stuck in local optimum**:
1. Reset state to explore fresh
2. Force exploration mode temporarily
3. Widen parameter ranges

**Force exploration**:
```yaml
OPTIMIZATION_MODE: explore
```

### Suggestions Too Aggressive

**Symptoms**: Large parameter changes, system instability

**Increase change penalty**:
```json
{
  "reward_weights": {
    "w_change": 0.5  // Up from 0.25
  }
}
```

**Tighten parameter ranges**:
```json
{
  "parameter_constraints": {
    "overrides": {
      "ChuckSpeedRPM": {"min": 90, "max": 110}  // Narrower
    }
  }
}
```

### Historical Pretraining Not Helping

**Check data quality**:
```sql
SELECT COUNT(*), AVG(reward), MIN(reward), MAX(reward)
FROM historical_episodes
WHERE equipment = 'Machine1';
```

**Requirements**:
- At least 100 episodes
- Variety in parameters (not all same)
- Reasonable reward distribution

---

## Logs Reference

### Enable Debug Logging

```yaml
OPTIMIZATION_LOG_LEVEL: DEBUG
```

### Key Log Messages

| Message | Meaning |
|---------|---------|
| `Episode N starting` | Episode began |
| `Warmup complete` | Measurement window starting |
| `Metrics:` | Raw collected data |
| `Reward: X.XX` | Calculated reward |
| `Suggestion:` | Parameter recommendation |
| `State saved` | Persisted to disk |
| `Connection lost` | OPC UA disconnected |

### Log Locations

| Log | Location |
|-----|----------|
| Backend stdout | `docker compose logs insight` |
| Backend file | `/app/logs/optimization.log` (if configured) |
| WebIQ console | Browser DevTools → Console |

---

## Getting Help

### Collect Diagnostic Info

```bash
# Save diagnostics
{
  echo "=== Status ===" 
  curl -s http://localhost:8088/optimization/status | jq .
  echo "=== Config ==="
  curl -s http://localhost:8088/optimization/config | jq .
  echo "=== Capabilities ==="
  curl -s http://localhost:8088/optimization/capabilities | jq .
  echo "=== Recent Logs ==="
  docker compose logs insight --tail=50
} > diagnostics.txt
```

### Common Issue Matrix

| Symptom | Check First | Likely Cause |
|---------|-------------|--------------|
| Offline | Backend health | Container not running |
| No params | Discovery | Wrong equipment path |
| No suggestions | Status API | Optimization disabled |
| Badge missing | Status API | No pending suggestion |
| Won't apply | OPC UA | Write permission |
| Low reward | Metrics | High anomaly score |
| Slow | Timing settings | Episode too frequent |
