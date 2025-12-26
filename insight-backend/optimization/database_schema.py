"""
Database schema and migration for optimization data storage.

Creates tables for:
- Optimizer states (full Bayesian optimizer state)
- Episodes (complete episode results with metrics)
- Suggestions (all optimization suggestions sent to HMI)

Run with:
    python -m optimization.database_schema --create
"""

import os
import logging
from typing import Optional

# Import database connection
from database.connection import get_db_connection

logger = logging.getLogger("insight.optimization.schema")

SCHEMA_VERSION = 1


def get_schema_sql() -> str:
    """
    Complete database schema for optimization storage.
    
    Tables:
    - optimizer_states: Pickled optimizer state with metadata
    - optimization_episodes: Episode results with full metrics
    - optimization_suggestions: Suggestions sent to operators
    - optimization_metrics: Time-series metrics for charting
    """
    return """
-- ============================================================================
-- OPTIMIZER STATE PERSISTENCE
-- ============================================================================

CREATE TABLE IF NOT EXISTS optimizer_states (
    id INT PRIMARY KEY AUTO_INCREMENT,
    equipment_id VARCHAR(50) NOT NULL,
    state_blob LONGBLOB NOT NULL COMMENT 'Pickled BayesianOptimizer state',
    
    -- Summary metadata (for queries without unpickling)
    n_observations INT NOT NULL DEFAULT 0,
    n_episodes INT NOT NULL DEFAULT 0,
    best_reward FLOAT NOT NULL DEFAULT 0.0,
    best_params JSON COMMENT 'Best setpoint configuration found',
    
    -- Adaptive learning state
    adaptive_bounds JSON COMMENT 'Learned parameter bounds',
    reward_weights JSON COMMENT 'Learned reward component weights',
    acquisition_params JSON COMMENT 'Exploration/exploitation balance',
    
    -- Configuration
    parameter_names JSON COMMENT 'List of optimized parameters',
    initial_bounds JSON COMMENT 'Initial safety limits',
    
    -- Metadata
    version INT NOT NULL DEFAULT 1 COMMENT 'Schema version for migrations',
    notes TEXT COMMENT 'Human-readable description',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    
    INDEX idx_equipment_created (equipment_id, created_at DESC),
    INDEX idx_equipment_reward (equipment_id, best_reward DESC)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='Bayesian optimizer state snapshots';


-- ============================================================================
-- EPISODE ARCHIVE
-- ============================================================================

CREATE TABLE IF NOT EXISTS optimization_episodes (
    id INT PRIMARY KEY AUTO_INCREMENT,
    equipment_id VARCHAR(50) NOT NULL,
    episode_id VARCHAR(100) UNIQUE NOT NULL,
    
    -- Setpoints applied
    setpoints JSON NOT NULL COMMENT 'Parameter configuration tested',
    
    -- Performance metrics
    reward FLOAT NOT NULL,
    throughput_per_min FLOAT,
    avg_anomaly_score FLOAT,
    max_anomaly_score FLOAT,
    alarm_fraction FLOAT COMMENT '0-1, fraction of time with alarms',
    scrap_fraction FLOAT COMMENT '0-1, estimated defect rate',
    setpoint_change_penalty FLOAT,
    
    -- Episode context
    episode_number INT COMMENT 'Sequential episode counter',
    duration_sec FLOAT COMMENT 'Episode duration',
    warmup_sec FLOAT COMMENT 'Warmup time excluded from metrics',
    
    -- Optimizer state at time of episode
    optimizer_observations INT COMMENT 'How many observations optimizer had',
    exploration_mode VARCHAR(20) COMMENT 'random, bayesian, exploit, etc.',
    
    -- Extra diagnostics
    extra_metrics JSON COMMENT 'Additional metrics for analysis',
    raw_trace_path VARCHAR(255) COMMENT 'Path to full time-series data if stored',
    
    -- Timestamps
    started_at TIMESTAMP NULL,
    completed_at TIMESTAMP NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    
    INDEX idx_equipment_episode (equipment_id, episode_number DESC),
    INDEX idx_equipment_reward (equipment_id, reward DESC),
    INDEX idx_completed (completed_at DESC)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='Optimization episode results';


-- ============================================================================
-- SUGGESTIONS TO OPERATORS
-- ============================================================================

CREATE TABLE IF NOT EXISTS optimization_suggestions (
    id INT PRIMARY KEY AUTO_INCREMENT,
    equipment_id VARCHAR(50) NOT NULL,
    
    -- Suggestion content
    target_parameter VARCHAR(50) NOT NULL COMMENT 'Parameter to adjust',
    current_value FLOAT COMMENT 'Current setpoint value',
    suggested_value FLOAT NOT NULL COMMENT 'Recommended new value',
    
    -- Justification
    reason TEXT COMMENT 'Why this change is suggested',
    analysis TEXT COMMENT 'Detailed analysis from LLM or heuristics',
    expected_improvement VARCHAR(255) COMMENT 'What improvement to expect',
    
    -- Confidence & severity
    confidence FLOAT COMMENT '0-1, optimizer confidence',
    severity VARCHAR(20) COMMENT 'low, medium, high',
    priority INT COMMENT '1-5, operator priority',
    
    -- Related data
    episode_id VARCHAR(100) COMMENT 'Episode that triggered suggestion',
    anomaly_id INT COMMENT 'Anomaly being addressed (FK to anomalies)',
    
    -- Bayesian context
    expected_reward FLOAT COMMENT 'Predicted reward if accepted',
    expected_reward_std FLOAT COMMENT 'Uncertainty in prediction',
    alternative_params JSON COMMENT 'Other good configurations',
    
    -- Operator interaction
    status ENUM('pending', 'accepted', 'rejected', 'expired') DEFAULT 'pending',
    operator_comment TEXT,
    accepted_at TIMESTAMP NULL,
    rejected_at TIMESTAMP NULL,
    
    -- Outcome tracking (if accepted)
    actual_reward FLOAT COMMENT 'Actual reward after implementing',
    actual_improvement FLOAT COMMENT 'Measured improvement',
    success BOOLEAN COMMENT 'Did it work as expected?',
    
    -- Timestamps
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMP NULL COMMENT 'When suggestion becomes stale',
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    
    INDEX idx_equipment_status (equipment_id, status, created_at DESC),
    INDEX idx_target_param (target_parameter, created_at DESC),
    INDEX idx_episode (episode_id),
    INDEX idx_anomaly (anomaly_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='Optimization suggestions to operators';


-- ============================================================================
-- TIME-SERIES METRICS (for charting)
-- ============================================================================

CREATE TABLE IF NOT EXISTS optimization_metrics (
    id BIGINT PRIMARY KEY AUTO_INCREMENT,
    equipment_id VARCHAR(50) NOT NULL,
    episode_id VARCHAR(100),
    
    -- Timestamp (high resolution for real-time charting)
    timestamp TIMESTAMP(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    
    -- Current setpoints
    setpoints JSON,
    
    -- Instantaneous metrics
    throughput FLOAT,
    anomaly_score FLOAT,
    alarm_active BOOLEAN,
    
    -- Cumulative metrics
    total_production INT COMMENT 'Cumulative bag count',
    total_anomalies INT COMMENT 'Cumulative anomaly count',
    
    INDEX idx_equipment_time (equipment_id, timestamp DESC),
    INDEX idx_episode_time (episode_id, timestamp)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='High-frequency optimization metrics';


-- ============================================================================
-- CONFIGURATION & METADATA
-- ============================================================================

CREATE TABLE IF NOT EXISTS optimization_config (
    id INT PRIMARY KEY AUTO_INCREMENT,
    equipment_id VARCHAR(50) NOT NULL UNIQUE,
    
    -- Optimization parameters
    enabled BOOLEAN DEFAULT TRUE,
    mode VARCHAR(20) DEFAULT 'bayesian' COMMENT 'bayesian, explore, exploit',
    interval_sec FLOAT DEFAULT 60.0,
    episode_duration_sec FLOAT DEFAULT 30.0,
    cooldown_sec FLOAT DEFAULT 120.0,
    
    -- Parameter bounds (safety limits)
    parameter_bounds JSON NOT NULL,
    baseline_setpoints JSON,
    
    -- Reward function weights
    reward_weights JSON COMMENT 'throughput, anomaly, scrap weights',
    
    -- State persistence
    state_path VARCHAR(255),
    auto_save_interval INT DEFAULT 5 COMMENT 'Save state every N episodes',
    
    -- Metadata
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    
    INDEX idx_equipment (equipment_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='Per-equipment optimization configuration';


-- ============================================================================
-- VIEWS FOR COMMON QUERIES
-- ============================================================================

CREATE OR REPLACE VIEW v_recent_episodes AS
SELECT 
    e.equipment_id,
    e.episode_id,
    e.episode_number,
    e.reward,
    e.throughput_per_min,
    e.avg_anomaly_score,
    JSON_UNQUOTE(JSON_EXTRACT(e.setpoints, '$.ChuckSpeedRPM')) as chuck_speed,
    e.completed_at,
    CASE 
        WHEN e.reward > LAG(e.reward) OVER (PARTITION BY e.equipment_id ORDER BY e.episode_number) 
        THEN 'improved'
        ELSE 'declined'
    END as trend
FROM optimization_episodes e
WHERE e.completed_at >= DATE_SUB(NOW(), INTERVAL 24 HOUR)
ORDER BY e.completed_at DESC;


CREATE OR REPLACE VIEW v_suggestion_summary AS
SELECT 
    equipment_id,
    status,
    COUNT(*) as count,
    AVG(confidence) as avg_confidence,
    SUM(CASE WHEN success = TRUE THEN 1 ELSE 0 END) as successful_count,
    MAX(created_at) as latest_suggestion
FROM optimization_suggestions
GROUP BY equipment_id, status;


CREATE OR REPLACE VIEW v_optimizer_progress AS
SELECT 
    equipment_id,
    MAX(n_observations) as total_observations,
    MAX(best_reward) as best_reward_found,
    MAX(created_at) as last_updated,
    JSON_UNQUOTE(JSON_EXTRACT(
        (SELECT best_params FROM optimizer_states os2 
         WHERE os2.equipment_id = os1.equipment_id 
         ORDER BY best_reward DESC LIMIT 1),
        '$.ChuckSpeedRPM'
    )) as best_chuck_speed
FROM optimizer_states os1
GROUP BY equipment_id;


-- ============================================================================
-- STORED PROCEDURES
-- ============================================================================

DELIMITER //

CREATE PROCEDURE IF NOT EXISTS sp_get_best_episodes(
    IN p_equipment_id VARCHAR(50),
    IN p_limit INT
)
BEGIN
    SELECT * FROM optimization_episodes
    WHERE equipment_id = p_equipment_id
    ORDER BY reward DESC
    LIMIT p_limit;
END //

CREATE PROCEDURE IF NOT EXISTS sp_accept_suggestion(
    IN p_suggestion_id INT,
    IN p_operator_comment TEXT
)
BEGIN
    UPDATE optimization_suggestions
    SET status = 'accepted',
        operator_comment = p_operator_comment,
        accepted_at = NOW()
    WHERE id = p_suggestion_id;
    
    SELECT * FROM optimization_suggestions WHERE id = p_suggestion_id;
END //

CREATE PROCEDURE IF NOT EXISTS sp_optimization_report(
    IN p_equipment_id VARCHAR(50),
    IN p_days INT
)
BEGIN
    -- Summary report
    SELECT 
        COUNT(DISTINCT episode_id) as total_episodes,
        AVG(reward) as avg_reward,
        MAX(reward) as best_reward,
        AVG(throughput_per_min) as avg_throughput,
        AVG(avg_anomaly_score) as avg_anomaly_score,
        SUM(CASE WHEN alarm_fraction > 0 THEN 1 ELSE 0 END) as episodes_with_alarms
    FROM optimization_episodes
    WHERE equipment_id = p_equipment_id
      AND completed_at >= DATE_SUB(NOW(), INTERVAL p_days DAY);
    
    -- Best configuration
    SELECT setpoints, reward, completed_at
    FROM optimization_episodes
    WHERE equipment_id = p_equipment_id
    ORDER BY reward DESC
    LIMIT 1;
    
    -- Recent suggestions
    SELECT target_parameter, suggested_value, status, confidence
    FROM optimization_suggestions
    WHERE equipment_id = p_equipment_id
    ORDER BY created_at DESC
    LIMIT 10;
END //

DELIMITER ;


-- ============================================================================
-- SCHEMA VERSION TRACKING
-- ============================================================================

CREATE TABLE IF NOT EXISTS schema_versions (
    component VARCHAR(50) PRIMARY KEY,
    version INT NOT NULL,
    applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO schema_versions (component, version) 
VALUES ('optimization', 1)
ON DUPLICATE KEY UPDATE version = 1, applied_at = NOW();
"""


def create_schema(conn):
    """
    Execute schema creation SQL.
    
    Args:
        conn: Database connection object
    """
    schema = get_schema_sql()
    
    cursor = conn.cursor()
    
    # Split SQL into logical sections
    sections = {
        'tables': [],
        'views': [],
        'procedures': []
    }
    
    # Remove DELIMITER statements
    schema = schema.replace('DELIMITER //', '').replace('DELIMITER ;', '')
    
    # Split into statements
    current_type = 'tables'
    current_stmt = []
    
    for line in schema.split('\n'):
        stripped = line.strip()
        
        # Skip empty lines and comments at statement boundaries
        if not stripped or stripped.startswith('--'):
            if current_stmt:
                current_stmt.append(line)
            continue
        
        # Detect statement type
        if 'CREATE TABLE' in stripped or 'CREATE TABLE IF NOT EXISTS' in stripped:
            current_type = 'tables'
        elif 'CREATE VIEW' in stripped or 'CREATE OR REPLACE VIEW' in stripped:
            if current_stmt:
                stmt = '\n'.join(current_stmt).strip()
                if stmt:
                    sections[current_type].append(stmt)
            current_stmt = []
            current_type = 'views'
        elif 'CREATE PROCEDURE' in stripped:
            if current_stmt:
                stmt = '\n'.join(current_stmt).strip()
                if stmt:
                    sections[current_type].append(stmt)
            current_stmt = []
            current_type = 'procedures'
        
        current_stmt.append(line)
        
        # Detect end of procedure (// marker)
        if stripped == '//':
            stmt = '\n'.join(current_stmt).strip()
            # Remove any trailing // markers
            stmt = stmt.replace('//', '').strip()
            if stmt:
                sections[current_type].append(stmt)
            current_stmt = []
        # Detect end of regular statement (semicolon)
        elif stripped.endswith(';') and current_type != 'procedures':
            stmt = '\n'.join(current_stmt).strip()
            if stmt and 'CREATE' in stmt:
                sections[current_type].append(stmt)
            current_stmt = []
    
    # Add final statement if exists
    if current_stmt:
        stmt = '\n'.join(current_stmt).strip()
        if stmt:
            sections[current_type].append(stmt)
    
    # Execute in order: tables -> views -> procedures
    total = sum(len(stmts) for stmts in sections.values())
    count = 0
    
    for section_name in ['tables', 'views', 'procedures']:
        for stmt in sections[section_name]:
            count += 1
            # Get first line for logging
            first_line = stmt.split('\n')[0][:80]
            logger.info(f"Executing {section_name} statement {count}/{total}: {first_line}...")
            
            try:
                cursor.execute(stmt)
                conn.commit()
            except Exception as e:
                logger.error(f"Failed to execute {section_name} statement {count}: {e}")
                logger.debug(f"Statement was: {stmt[:200]}...")
    
    cursor.close()
    logger.info("✅ Schema created successfully")


def drop_schema(conn):
    """Drop all optimization tables (DANGEROUS!)."""
    cursor = conn.cursor()
    
    tables = [
        'optimization_metrics',
        'optimization_suggestions',
        'optimization_episodes',
        'optimizer_states',
        'optimization_config',
    ]
    
    cursor.execute("SET FOREIGN_KEY_CHECKS=0")
    
    for table in tables:
        logger.warning(f"Dropping table {table}")
        cursor.execute(f"DROP TABLE IF EXISTS {table}")
    
    cursor.execute("DROP VIEW IF EXISTS v_recent_episodes")
    cursor.execute("DROP VIEW IF EXISTS v_suggestion_summary")
    cursor.execute("DROP VIEW IF EXISTS v_optimizer_progress")
    
    cursor.execute("DROP PROCEDURE IF EXISTS sp_get_best_episodes")
    cursor.execute("DROP PROCEDURE IF EXISTS sp_accept_suggestion")
    cursor.execute("DROP PROCEDURE IF EXISTS sp_optimization_report")
    
    cursor.execute("SET FOREIGN_KEY_CHECKS=1")
    
    conn.commit()
    cursor.close()
    
    logger.info("✅ Schema dropped")


def main():
    """CLI for schema management."""
    import argparse
    
    parser = argparse.ArgumentParser(description="Optimization database schema manager")
    parser.add_argument("--create", action="store_true", help="Create schema")
    parser.add_argument("--drop", action="store_true", help="Drop schema (DANGEROUS)")
    parser.add_argument("--export", action="store_true", help="Export schema SQL to file")
    parser.add_argument("--output", default="schema.sql", help="Output file for export")
    
    args = parser.parse_args()
    
    logging.basicConfig(level=logging.INFO)
    
    if args.export:
        schema = get_schema_sql()
        with open(args.output, 'w') as f:
            f.write(schema)
        logger.info(f"✅ Schema exported to {args.output}")
        return
    
    if args.create:
        conn = get_db_connection()
        create_schema(conn)
        conn.close()
        logger.info("✅ Schema created successfully!")
    
    if args.drop:
        confirm = input("⚠️  This will DELETE all optimization data. Type 'DELETE' to confirm: ")
        if confirm == "DELETE":
            conn = get_db_connection()
            drop_schema(conn)
            conn.close()
        else:
            logger.info("Cancelled")


if __name__ == "__main__":
    main()
