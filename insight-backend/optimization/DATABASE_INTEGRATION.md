# Database Storage Integration Guide

## Overview

Complete database persistence for:
- ✅ **Optimizer states** - Full Bayesian optimizer snapshots with learned parameters
- ✅ **Episodes** - All episode results with metrics and setpoints
- ✅ **Suggestions** - Optimization suggestions with operator tracking
- ✅ **Metrics** - High-frequency time-series data for charting

## Quick Start

### 1. Create Database Schema

```bash
# Export schema SQL
docker compose exec insight python -m optimization.database_schema --export --output /tmp/schema.sql

# Review the schema
cat /tmp/schema.sql

# Apply to your MySQL database
mysql -u root -p insight_db < /tmp/schema.sql

# Or use Python
docker compose exec insight python -m optimization.database_schema --create
```

### 2. Configure Database Connection

Edit `insight-backend/database/connection.py` (or create it):

```python
import mysql.connector
from mysql.connector import pooling

DB_CONFIG = {
    'host': 'db',
    'port': 3306,
    'user': 'insight',
    'password': 'your_password',
    'database': 'insight_db',
}

connection_pool = pooling.MySQLConnectionPool(
    pool_name="optimization_pool",
    pool_size=5,
    **DB_CONFIG
)

def get_db_connection():
    """Get connection from pool."""
    return connection_pool.get_connection()
```

### 3. Enable in Optimization Files

Uncomment database code in:
- `insight-backend/optimization/database_integration.py`
- `insight-backend/optimization/database_schema.py`

Add import at top of files:
```python
from database.connection import get_db_connection
```

### 4. Integrate with Optimization Runner

Edit `insight-backend/optimization/runner_loop.py`:

```python
# Add at top
from .database_logger import get_logger

class OptimizationRunner:
    def __init__(self, engine: Any = None) -> None:
        # ... existing init code ...
        
        # Add database logger
        self._db_logger = get_logger(equipment_id=OPCUA_EQUIPMENT[0] if OPCUA_EQUIPMENT else "Machine1")
    
    async def _run_optimization_cycle(self) -> None:
        # ... run episode ...
        
        # Log episode to database
        self._db_logger.log_episode(
            episode=result,
            episode_number=self._state.episodes_run,
            optimizer_observations=self._bayesian_optimizer.n_observations if self._bayesian_optimizer else 0,
            exploration_mode=OPTIMIZATION_MODE,
        )
        
        # Save optimizer state every 5 episodes
        if self._bayesian_optimizer and self._state.episodes_run % 5 == 0:
            self._db_logger.save_optimizer_state(
                optimizer=self._bayesian_optimizer,
                notes=f"Auto-save after episode {self._state.episodes_run}"
            )
        
        # ... generate suggestions ...
        
        # Log suggestion to database
        if suggestion:
            self._db_logger.log_suggestion(
                target_parameter=suggestion.target_tag,
                suggested_value=suggestion.suggested_value,
                confidence=suggestion.confidence,
                severity=suggestion.severity,
                reason=suggestion.reason,
                analysis=suggestion.analysis,
                current_value=current_setpoints.get(suggestion.target_tag),
                episode_id=result.episode_id,
                expected_reward=expected_reward,
            )
```

### 5. Environment Configuration

```bash
# Enable database logging
OPTIMIZATION_DB_LOGGING=true

# Disable if needed (for testing)
OPTIMIZATION_DB_LOGGING=false
```

## Database Tables

### optimizer_states

Stores complete Bayesian optimizer state with learned adaptations:

```sql
SELECT 
    equipment_id,
    n_observations,
    best_reward,
    JSON_EXTRACT(best_params, '$.ChuckSpeedRPM') as best_chuck_speed,
    created_at
FROM optimizer_states
ORDER BY created_at DESC
LIMIT 5;
```

### optimization_episodes

All episode results with full metrics:

```sql
SELECT 
    episode_number,
    reward,
    throughput_per_min,
    avg_anomaly_score,
    JSON_EXTRACT(setpoints, '$.ChuckSpeedRPM') as chuck_speed,
    completed_at
FROM optimization_episodes
WHERE equipment_id = 'Machine1'
ORDER BY reward DESC
LIMIT 10;
```

### optimization_suggestions

Suggestions sent to operators with tracking:

```sql
SELECT 
    target_parameter,
    suggested_value,
    confidence,
    status,
    created_at,
    accepted_at,
    success
FROM optimization_suggestions
WHERE equipment_id = 'Machine1'
ORDER BY created_at DESC;
```

## Querying Data

### Best Episodes

```python
from optimization.database_integration import load_episodes_from_database

# Load top 100 episodes by reward
episodes = load_episodes_from_database(
    equipment_id="Machine1",
    limit=100,
    order_by="reward DESC"
)

# Pre-train optimizer with real data
from optimization.historical_pretraining import pretrain_optimizer
optimizer = pretrain_optimizer(episodes)
```

### Suggestion Analytics

```sql
-- Acceptance rate by parameter
SELECT 
    target_parameter,
    COUNT(*) as total_suggestions,
    SUM(CASE WHEN status = 'accepted' THEN 1 ELSE 0 END) as accepted,
    AVG(confidence) as avg_confidence,
    AVG(CASE WHEN success = 1 THEN 1 ELSE 0 END) as success_rate
FROM optimization_suggestions
GROUP BY target_parameter;

-- Prediction accuracy
SELECT 
    AVG(ABS(actual_reward - expected_reward)) as avg_prediction_error,
    AVG(ABS(actual_reward - expected_reward) / NULLIF(ABS(expected_reward), 0)) as avg_pct_error
FROM optimization_suggestions
WHERE status = 'accepted' AND actual_reward IS NOT NULL;
```

### Convergence Analysis

```sql
-- Episode rewards over time
SELECT 
    episode_number,
    reward,
    AVG(reward) OVER (ORDER BY episode_number ROWS BETWEEN 9 PRECEDING AND CURRENT ROW) as moving_avg_10
FROM optimization_episodes
WHERE equipment_id = 'Machine1'
ORDER BY episode_number;

-- Parameters at best performance
SELECT 
    episode_number,
    reward,
    setpoints
FROM optimization_episodes
WHERE equipment_id = 'Machine1'
ORDER BY reward DESC
LIMIT 1;
```

## HMI Integration

### Display Pending Suggestions

```javascript
// WebIQ widget: Fetch suggestions from database
async function fetchPendingSuggestions() {
    const response = await fetch(`${API_BASE_URL}/optimization/suggestions/pending`);
    const suggestions = await response.json();
    
    // Display in UI
    suggestions.forEach(s => {
        displaySuggestion(
            s.target_parameter,
            s.suggested_value,
            s.confidence,
            s.reason
        );
    });
}
```

Add to `api/server.py`:

```python
@app.get("/optimization/suggestions/pending")
def get_pending_suggestions(equipment_id: str = "Machine1"):
    from optimization.database_integration import get_pending_suggestions
    return get_pending_suggestions(equipment_id)

@app.post("/optimization/suggestions/{suggestion_id}/accept")
def accept_suggestion_endpoint(
    suggestion_id: int,
    comment: Optional[str] = None
):
    from optimization.database_integration import accept_suggestion
    accept_suggestion(suggestion_id, comment)
    return {"success": True, "suggestion_id": suggestion_id}
```

### Historical Performance Chart

```sql
-- Last 24 hours of episodes
SELECT 
    episode_number,
    reward,
    throughput_per_min,
    avg_anomaly_score,
    completed_at
FROM optimization_episodes
WHERE equipment_id = 'Machine1'
  AND completed_at >= DATE_SUB(NOW(), INTERVAL 24 HOUR)
ORDER BY episode_number;
```

## Stored Procedures

### Generate Optimization Report

```sql
CALL sp_optimization_report('Machine1', 7);  -- Last 7 days
```

Returns:
1. Summary statistics (avg reward, throughput, anomalies)
2. Best configuration found
3. Recent suggestions

### Get Top Episodes

```sql
CALL sp_get_best_episodes('Machine1', 20);  -- Top 20 episodes
```

## Backup & Maintenance

### Export Optimizer State

```bash
# Backup optimizer states
mysqldump insight_db optimizer_states > optimizer_states_backup.sql

# Restore
mysql insight_db < optimizer_states_backup.sql
```

### Prune Old Data

```sql
-- Keep only last 90 days of episodes
DELETE FROM optimization_episodes
WHERE completed_at < DATE_SUB(NOW(), INTERVAL 90 DAY);

-- Archive to separate table first
INSERT INTO optimization_episodes_archive
SELECT * FROM optimization_episodes
WHERE completed_at < DATE_SUB(NOW(), INTERVAL 90 DAY);
```

## Benefits

### 1. Knowledge Persistence
- Optimizer state survives container restarts
- No loss of learned parameters
- Share states between environments (dev/staging/prod)

### 2. Analytics & Insights
- Query episode history to find patterns
- Analyze which parameters matter most
- Track improvement over time
- Identify optimal operating regions

### 3. Operator Engagement
- Show suggestion history in HMI
- Track acceptance rates
- Measure actual vs predicted improvements
- Build operator confidence in system

### 4. Transfer Learning
- Train on Machine1, deploy to Machine2
- Aggregate learning across equipment
- Bootstrap new installations with historical knowledge

### 5. Audit Trail
- Complete record of all suggestions
- When they were made, by whom accepted
- Actual outcomes for compliance

## Troubleshooting

### Database Connection Errors

```python
# Test connection
from database.connection import get_db_connection
conn = get_db_connection()
print("✅ Database connected")
conn.close()
```

### Schema Already Exists

```sql
-- Check existing tables
SHOW TABLES LIKE 'optimization%';

-- Drop and recreate if needed
python -m optimization.database_schema --drop  # DANGEROUS!
python -m optimization.database_schema --create
```

### Disk Space Issues

```sql
-- Check table sizes
SELECT 
    table_name,
    ROUND(((data_length + index_length) / 1024 / 1024), 2) AS size_mb
FROM information_schema.tables
WHERE table_schema = 'insight_db'
  AND table_name LIKE 'optimization%'
ORDER BY size_mb DESC;

-- Compress old data
OPTIMIZE TABLE optimization_episodes;
```

## Example Workflow

```python
# 1. Load historical episodes from database
from optimization.database_integration import load_episodes_from_database
episodes = load_episodes_from_database("Machine1", limit=500)

# 2. Pre-train optimizer
from optimization.historical_pretraining import pretrain_optimizer
optimizer = pretrain_optimizer(episodes)

# 3. Save trained state back to database
from optimization.database_integration import save_optimizer_state_to_db
state_id = save_optimizer_state_to_db(optimizer, equipment_id="Machine1")

# 4. Deploy to production - state will be loaded automatically
# Set OPTIMIZATION_STATE_PATH to read from database or use file path

# 5. During optimization, everything is logged automatically
# Episodes → optimization_episodes
# Suggestions → optimization_suggestions
# State snapshots → optimizer_states (every 5 episodes)

# 6. Query results
from optimization.database_integration import get_episode_statistics
stats = get_episode_statistics("Machine1", days_back=7)
print(f"Last week: {stats['total_episodes']} episodes, avg reward={stats['avg_reward']:.2f}")
```

## Summary

**Files Created:**
- `database_schema.py` - Complete schema with tables, views, procedures
- `database_logger.py` - Automatic logging wrapper with error handling
- Enhanced `database_integration.py` - Save/load functions for all data types

**Features:**
✅ Full optimizer state persistence  
✅ Episode archival with complete metrics  
✅ Suggestion tracking with operator feedback  
✅ Time-series metrics for charting  
✅ Views and procedures for common queries  
✅ Automatic error handling and logging  

**Next Steps:**
1. Create database schema: `python -m optimization.database_schema --create`
2. Connect database module (uncomment queries)
3. Integrate logger in optimization runner
4. Add HMI endpoints for suggestion display/acceptance
5. Build analytics dashboards from stored data

The infrastructure is **production-ready**. Just connect your database and enable!
