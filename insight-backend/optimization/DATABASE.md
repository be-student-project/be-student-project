# Database Integration

PostgreSQL integration for optimization logging and persistence.

---

## Table of Contents

- [Overview](#overview)
- [Schema](#schema)
- [Episode Logging](#episode-logging)
- [Query Examples](#query-examples)
- [Maintenance](#maintenance)
- [Troubleshooting](#troubleshooting)

---

## Overview

The optimization system logs all episodes to PostgreSQL for:
- Performance analysis
- Historical pretraining
- Audit trails
- Dashboard metrics

### Connection

```yaml
# compose.yml
DATABASE_URL: postgresql://user:password@timescaledb:5432/insight
```

---

## Schema

### optimization_episodes

Primary table for episode data.

```sql
CREATE TABLE optimization_episodes (
    id              SERIAL PRIMARY KEY,
    timestamp       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    equipment       VARCHAR(100) NOT NULL,
    episode_number  INTEGER NOT NULL,
    
    -- Parameters (JSONB for flexibility)
    parameters      JSONB NOT NULL,
    
    -- Metrics
    throughput      FLOAT,
    anomaly_score   FLOAT,
    alarm_fraction  FLOAT,
    scrap_fraction  FLOAT,
    
    -- Reward
    reward          FLOAT NOT NULL,
    
    -- Metadata
    mode            VARCHAR(50),
    exploration_rate FLOAT,
    duration_sec    FLOAT,
    
    -- Indexing
    CONSTRAINT unique_episode UNIQUE (equipment, episode_number)
);

-- Indexes for common queries
CREATE INDEX idx_episodes_equipment ON optimization_episodes(equipment);
CREATE INDEX idx_episodes_timestamp ON optimization_episodes(timestamp);
CREATE INDEX idx_episodes_reward ON optimization_episodes(reward DESC);
```

### optimization_suggestions

Tracks all suggestions made and their outcomes.

```sql
CREATE TABLE optimization_suggestions (
    id              SERIAL PRIMARY KEY,
    timestamp       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    equipment       VARCHAR(100) NOT NULL,
    episode_id      INTEGER REFERENCES optimization_episodes(id),
    
    -- Suggestion details
    parameter_name  VARCHAR(100) NOT NULL,
    current_value   FLOAT NOT NULL,
    suggested_value FLOAT NOT NULL,
    
    -- Outcome
    applied         BOOLEAN DEFAULT FALSE,
    applied_at      TIMESTAMPTZ,
    result_reward   FLOAT
);

CREATE INDEX idx_suggestions_equipment ON optimization_suggestions(equipment);
CREATE INDEX idx_suggestions_applied ON optimization_suggestions(applied);
```

### optimization_state

Stores optimizer state snapshots.

```sql
CREATE TABLE optimization_state (
    id              SERIAL PRIMARY KEY,
    equipment       VARCHAR(100) NOT NULL UNIQUE,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    
    -- State data (pickled or JSON)
    state_data      BYTEA,
    state_json      JSONB,
    
    -- Metadata
    episode_count   INTEGER,
    best_reward     FLOAT,
    best_params     JSONB
);
```

---

## Episode Logging

### Automatic Logging

Every optimization episode is automatically logged:

```python
# In runner.py
async def run_episode():
    # ... run episode ...
    
    # Log to database
    await database_logger.log_episode(
        equipment=equipment,
        episode_number=episode_count,
        parameters=current_params,
        metrics={
            "throughput": throughput,
            "anomaly_score": anomaly,
            "alarm_fraction": alarms,
            "scrap_fraction": scrap
        },
        reward=reward,
        mode=current_mode,
        exploration_rate=kappa
    )
```

### Log Entry Example

```json
{
    "id": 1234,
    "timestamp": "2024-01-15T10:30:35Z",
    "equipment": "Machine1",
    "episode_number": 42,
    "parameters": {
        "ChuckSpeedRPM": 95.0,
        "FilmTension": 12.5,
        "CuttingDelay": 0.8
    },
    "throughput": 98.5,
    "anomaly_score": 0.3,
    "alarm_fraction": 0.0,
    "scrap_fraction": 0.05,
    "reward": 0.72,
    "mode": "bayesian",
    "exploration_rate": 1.2,
    "duration_sec": 30.0
}
```

---

## Query Examples

### Recent Episodes

```sql
-- Last 10 episodes for Machine1
SELECT timestamp, episode_number, reward, 
       parameters->>'ChuckSpeedRPM' as speed
FROM optimization_episodes
WHERE equipment = 'Machine1'
ORDER BY timestamp DESC
LIMIT 10;
```

### Best Configurations

```sql
-- Top 5 best-performing parameter sets
SELECT parameters, reward, timestamp
FROM optimization_episodes
WHERE equipment = 'Machine1'
  AND timestamp > NOW() - INTERVAL '7 days'
ORDER BY reward DESC
LIMIT 5;
```

### Reward Trend

```sql
-- Daily average reward
SELECT DATE(timestamp) as day,
       AVG(reward) as avg_reward,
       COUNT(*) as episodes
FROM optimization_episodes
WHERE equipment = 'Machine1'
GROUP BY DATE(timestamp)
ORDER BY day DESC
LIMIT 30;
```

### Parameter Impact

```sql
-- Correlation between ChuckSpeedRPM and reward
SELECT 
    ROUND((parameters->>'ChuckSpeedRPM')::numeric, 0) as speed_bucket,
    AVG(reward) as avg_reward,
    COUNT(*) as count
FROM optimization_episodes
WHERE equipment = 'Machine1'
GROUP BY speed_bucket
ORDER BY speed_bucket;
```

### Suggestion Success Rate

```sql
-- Applied vs not applied suggestions
SELECT 
    applied,
    COUNT(*) as count,
    AVG(suggested_value - current_value) as avg_change
FROM optimization_suggestions
WHERE equipment = 'Machine1'
GROUP BY applied;
```

### Exploration Mode Distribution

```sql
-- How often each mode is used
SELECT mode, 
       COUNT(*) as episodes,
       AVG(reward) as avg_reward
FROM optimization_episodes
WHERE equipment = 'Machine1'
GROUP BY mode;
```

---

## API Endpoints

### Get Episode History

```bash
curl "http://localhost:8088/optimization/history?equipment=Machine1&limit=100"
```

Response:
```json
{
    "equipment": "Machine1",
    "episodes": [
        {
            "episode_number": 42,
            "timestamp": "2024-01-15T10:30:35Z",
            "reward": 0.72,
            "parameters": {...}
        }
    ],
    "total_count": 500
}
```

### Get Performance Stats

```bash
curl "http://localhost:8088/optimization/stats?equipment=Machine1&days=7"
```

Response:
```json
{
    "equipment": "Machine1",
    "period_days": 7,
    "total_episodes": 168,
    "avg_reward": 0.68,
    "best_reward": 0.92,
    "worst_reward": 0.15,
    "reward_trend": "improving"
}
```

---

## Maintenance

### Retention Policy

Configure data retention to manage database size:

```sql
-- Delete episodes older than 90 days
DELETE FROM optimization_episodes
WHERE timestamp < NOW() - INTERVAL '90 days';

-- Or use TimescaleDB retention policy
SELECT add_retention_policy('optimization_episodes', INTERVAL '90 days');
```

### Archiving

Export old data before deletion:

```bash
# Export to CSV
psql -d insight -c "\COPY (
    SELECT * FROM optimization_episodes 
    WHERE timestamp < NOW() - INTERVAL '30 days'
) TO '/backup/episodes_archive.csv' WITH CSV HEADER"
```

### Vacuuming

Run periodically after large deletes:

```sql
VACUUM ANALYZE optimization_episodes;
```

### Index Maintenance

```sql
-- Rebuild indexes if performance degrades
REINDEX TABLE optimization_episodes;
```

---

## TimescaleDB Integration

For large-scale deployments, use TimescaleDB hypertables:

### Convert to Hypertable

```sql
-- Create hypertable for time-series optimization
SELECT create_hypertable('optimization_episodes', 'timestamp',
    chunk_time_interval => INTERVAL '1 day'
);
```

### Compression

```sql
-- Enable compression for older data
ALTER TABLE optimization_episodes SET (
    timescaledb.compress,
    timescaledb.compress_segmentby = 'equipment'
);

-- Compress chunks older than 7 days
SELECT add_compression_policy('optimization_episodes', INTERVAL '7 days');
```

### Continuous Aggregates

```sql
-- Pre-compute hourly statistics
CREATE MATERIALIZED VIEW optimization_hourly
WITH (timescaledb.continuous) AS
SELECT 
    time_bucket('1 hour', timestamp) AS hour,
    equipment,
    AVG(reward) as avg_reward,
    MAX(reward) as max_reward,
    COUNT(*) as episode_count
FROM optimization_episodes
GROUP BY hour, equipment;
```

---

## Troubleshooting

### Connection Issues

```bash
# Test database connection
psql postgresql://user:password@timescaledb:5432/insight -c "SELECT 1"

# Check from container
docker compose exec insight python -c "
from database.connection import get_db
print(get_db().execute('SELECT 1').fetchone())
"
```

### Missing Tables

```bash
# Run migrations
docker compose exec insight python -m optimization.database_schema
```

### Slow Queries

```sql
-- Check query plan
EXPLAIN ANALYZE
SELECT * FROM optimization_episodes
WHERE equipment = 'Machine1'
ORDER BY timestamp DESC
LIMIT 100;

-- Add missing indexes
CREATE INDEX CONCURRENTLY idx_episodes_equip_time 
ON optimization_episodes(equipment, timestamp DESC);
```

### Disk Space

```sql
-- Check table sizes
SELECT 
    relname as table,
    pg_size_pretty(pg_total_relation_size(relid)) as total_size
FROM pg_catalog.pg_statio_user_tables
ORDER BY pg_total_relation_size(relid) DESC;
```

### Data Integrity

```sql
-- Check for gaps in episode numbers
SELECT equipment, 
       MIN(episode_number) as min_ep,
       MAX(episode_number) as max_ep,
       COUNT(*) as count,
       MAX(episode_number) - MIN(episode_number) + 1 - COUNT(*) as gaps
FROM optimization_episodes
GROUP BY equipment;
```

---

## Backup & Recovery

### Backup

```bash
# Full backup
pg_dump -h timescaledb -U user insight > backup.sql

# Episodes only
pg_dump -h timescaledb -U user -t optimization_episodes insight > episodes.sql
```

### Restore

```bash
# Restore from backup
psql -h timescaledb -U user insight < backup.sql
```

### Point-in-Time Recovery

With proper WAL archiving configured:

```bash
# Recover to specific timestamp
pg_restore --target-time="2024-01-15 10:00:00" ...
```
