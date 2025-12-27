"""
Database integration for historical episode loading and optimizer state persistence.

This module provides functions to:
1. Load historical episodes from MySQL anomalies table
2. Save/load optimizer states to database
3. Query episode performance metrics
4. Transfer learning between equipment
"""

import logging
from typing import List, Dict, Optional, Tuple, Any
from datetime import datetime, timedelta
import json
import pickle

from .models import EpisodeResult, EpisodeMetrics
from .bayesian import BayesianOptimizer

# Import database connection
from database.connection import get_db_connection

logger = logging.getLogger("insight.optimization.database")


def load_episodes_from_anomalies(
    equipment_id: str = "Machine1",
    limit: int = 100,
    days_back: int = 30,
    min_severity: int = 2,
) -> List[EpisodeResult]:
    """
    Load historical episodes from anomalies table.
    
    Maps anomaly data to EpisodeResult by:
    - Anomaly severity → metrics
    - Resolution time → episode duration
    - Ratio value → anomaly score
    
    Args:
        equipment_id: Machine to query
        limit: Max episodes to return
        days_back: How many days of history to query
        min_severity: Minimum severity to include (1-5)
    
    Returns:
        List of reconstructed EpisodeResults
    """
    # NOTE: This function is a template for loading historical data
    # Currently returns empty list - implement actual database query when needed
    
    logger.warning("Database query not implemented, returning empty list")
    return []


def estimate_throughput(anomaly_row: Dict[str, Any]) -> float:
    """
    Estimate throughput from anomaly data.
    
    Uses heuristics:
    - Low severity → assume normal production
    - High severity → assume reduced throughput
    - Anomaly type hints (e.g., "web_break" → 0 throughput)
    """
    severity = anomaly_row['severity']
    anomaly_type = anomaly_row['anomaly_type']
    
    # Base throughput estimate
    base = 100.0
    
    # Severity impact
    if severity == 1:
        throughput = base * 0.95  # Minor impact
    elif severity == 2:
        throughput = base * 0.85
    elif severity == 3:
        throughput = base * 0.60
    elif severity == 4:
        throughput = base * 0.30
    else:  # severity 5
        throughput = 0.0  # Machine stopped
    
    # Type-specific adjustments
    if 'break' in anomaly_type or 'jam' in anomaly_type:
        throughput = 0.0
    elif 'drift' in anomaly_type:
        throughput *= 0.7
    
    return throughput


def severity_to_scrap_fraction(severity: int) -> float:
    """Map anomaly severity to scrap fraction."""
    return min(0.9, severity * 0.15)


def infer_setpoints_at_timestamp(
    equipment_id: str,
    timestamp: datetime,
) -> Dict[str, float]:
    """
    Infer machine setpoints at a given timestamp.
    
    Options:
    1. Query OPC UA historical data archive
    2. Query application logs for parameter changes
    3. Use baseline defaults as approximation
    
    Returns:
        Best-guess setpoint configuration
    """
    # NOTE: This function is a template for historical setpoint retrieval
    # Currently returns baseline defaults - implement actual query when OPC UA history available
    
    # Fallback: return baseline
    from .backend import DEFAULT_BASELINE_SETPOINTS
    logger.debug(f"Using baseline setpoints for {timestamp} (historical query not implemented)")
    return dict(DEFAULT_BASELINE_SETPOINTS)


def save_optimizer_state_to_db(
    optimizer: BayesianOptimizer,
    equipment_id: str = "Machine1",
    metadata: Optional[Dict[str, Any]] = None,
) -> int:
    """
    Save optimizer state to database for persistent storage.
    
    Args:
        optimizer: BayesianOptimizer to save
        equipment_id: Equipment this state applies to
        metadata: Optional additional metadata
    
    Returns:
        Database ID of saved state
    """
    state_blob = pickle.dumps({
        'optimizer': optimizer._optimizer,
        'observations': optimizer._observations,
        'episode_history': optimizer._episode_history,
        'best_params': optimizer._best_params,
        'best_reward': optimizer._best_reward,
        'adaptive_bounds': optimizer._adaptive_bounds,
        'reward_weights': optimizer._reward_weights,
    })
    
    best_params, best_reward = optimizer.get_best()
    
    query = '''
        INSERT INTO optimizer_states (
            equipment_id,
            state_blob,
            n_observations,
            n_episodes,
            best_reward,
            best_params,
            adaptive_bounds,
            notes
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
    '''
    
    # Prepare notes from metadata
    notes = None
    if metadata:
        notes = json.dumps(metadata)
    
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(query, (
        equipment_id,
        state_blob,
        optimizer.n_observations,
        len(optimizer._episode_history),
        best_reward,
        json.dumps(best_params),
        json.dumps(optimizer.adaptive_bounds) if hasattr(optimizer, 'adaptive_bounds') else None,
        notes,
    ))
    state_id = cursor.lastrowid
    conn.commit()
    cursor.close()
    conn.close()
    
    logger.info(f"Saved optimizer state to database (ID={state_id})")
    return state_id


def load_optimizer_state_from_db(
    equipment_id: str = "Machine1",
    state_id: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """
    Load optimizer state from database.
    
    Args:
        equipment_id: Equipment to load state for
        state_id: Specific state ID, or None for latest
    
    Returns:
        Unpickled optimizer state dict, or None if not found
    """
    if state_id:
        query = '''
            SELECT state_blob 
            FROM optimizer_states 
            WHERE id = %s AND equipment_id = %s
        '''
        params = (state_id, equipment_id)
    else:
        query = '''
            SELECT state_blob
            FROM optimizer_states
            WHERE equipment_id = %s
            ORDER BY created_at DESC
            LIMIT 1
        '''
        params = (equipment_id,)
    
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(query, params)
    row = cursor.fetchone()
    cursor.close()
    conn.close()
    
    if row:
        state = pickle.loads(row[0])
        logger.info(f"Loaded optimizer state from database for {equipment_id}")
        return state
    
    logger.info(f"No optimizer state found in database for {equipment_id}")
    return None


def get_episode_statistics(
    equipment_id: str = "Machine1",
    days_back: int = 30,
) -> Dict[str, Any]:
    """
    Query database for episode performance statistics.
    
    Returns:
        Dict with aggregate metrics like:
        - Total episodes
        - Average reward
        - Best/worst configurations
        - Anomaly frequency by type
    """
    # TODO: Implement statistics query
    """
    query = '''
        SELECT 
            COUNT(*) as total_episodes,
            AVG(ratio_value) as avg_anomaly_score,
            SUM(CASE WHEN severity >= 4 THEN 1 ELSE 0 END) as critical_count,
            anomaly_type,
            COUNT(*) as type_count
        FROM anomalies
        WHERE equipment_id = %s
          AND timestamp >= DATE_SUB(NOW(), INTERVAL %s DAY)
        GROUP BY anomaly_type
        ORDER BY type_count DESC
    '''
    """
    
    return {
        "total_episodes": 0,
        "avg_anomaly_score": 0.0,
        "critical_count": 0,
        "top_anomaly_types": [],
    }


def create_database_schema():
    """
    Create database tables for optimizer state storage.
    
    Run this once to set up the schema.
    """
    schema_sql = """
    CREATE TABLE IF NOT EXISTS optimizer_states (
        id INT PRIMARY KEY AUTO_INCREMENT,
        equipment_id VARCHAR(50) NOT NULL,
        state_blob LONGBLOB NOT NULL,
        n_observations INT NOT NULL,
        n_episodes INT NOT NULL,
        best_reward FLOAT NOT NULL,
        best_params_json JSON,
        adaptive_bounds_json JSON,
        reward_weights_json JSON,
        metadata_json JSON,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        INDEX idx_equipment_created (equipment_id, created_at DESC)
    );
    
    CREATE TABLE IF NOT EXISTS episode_archive (
        id INT PRIMARY KEY AUTO_INCREMENT,
        equipment_id VARCHAR(50) NOT NULL,
        episode_id VARCHAR(100) UNIQUE NOT NULL,
        setpoints_json JSON NOT NULL,
        reward FLOAT NOT NULL,
        throughput_per_min FLOAT,
        avg_anomaly_score FLOAT,
        alarm_fraction FLOAT,
        scrap_fraction FLOAT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        INDEX idx_equipment_reward (equipment_id, reward DESC)
    );
    """
    
    # TODO: Execute schema creation
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    for statement in schema_sql.split(';'):
        if statement.strip():
            cursor.execute(statement)
    conn.commit()
    cursor.close()
    conn.close()
    logger.info("Created optimizer state database schema")
    """
    
    logger.info("Schema SQL:\n" + schema_sql)


def archive_episode_to_db(
    episode: EpisodeResult, 
    equipment_id: str = "Machine1",
    episode_number: Optional[int] = None,
    optimizer_observations: Optional[int] = None,
):
    """
    Save a complete episode result to database for future training.
    
    Args:
        episode: EpisodeResult to archive
        equipment_id: Equipment identifier
        episode_number: Sequential episode counter
        optimizer_observations: Number of observations optimizer had
    """
    query = '''
        INSERT INTO optimization_episodes (
            equipment_id,
            episode_id,
            setpoints,
            reward,
            throughput_per_min,
            avg_anomaly_score,
            max_anomaly_score,
            alarm_fraction,
            scrap_fraction,
            setpoint_change_penalty,
            episode_number,
            optimizer_observations,
            extra_metrics
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    '''
    
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(query, (
        equipment_id,
        episode.episode_id,
        json.dumps(episode.setpoints),
        episode.reward,
        episode.metrics.throughput_per_minute,
        episode.metrics.avg_anomaly_score,
        episode.metrics.max_anomaly_score,
        episode.metrics.alarm_fraction,
        episode.metrics.scrap_fraction,
        episode.metrics.setpoint_change_penalty,
        episode_number,
        optimizer_observations,
        json.dumps(episode.metrics.extra),
    ))
    episode_db_id = cursor.lastrowid
    conn.commit()
    cursor.close()
    conn.close()
    
    logger.info(f"Archived episode {episode.episode_id} to database (ID={episode_db_id})")
    return episode_db_id


def save_suggestion_to_db(
    equipment_id: str,
    target_parameter: str,
    suggested_value: float,
    confidence: float,
    severity: str,
    reason: str,
    analysis: Optional[str] = None,
    current_value: Optional[float] = None,
    episode_id: Optional[str] = None,
    anomaly_id: Optional[int] = None,
    expected_reward: Optional[float] = None,
    expires_in_hours: int = 24,
) -> int:
    """
    Save an optimization suggestion to database.
    
    Enables tracking of:
    - Which suggestions were given
    - Operator acceptance/rejection
    - Actual outcomes vs predictions
    
    Args:
        equipment_id: Target equipment
        target_parameter: Parameter name (e.g., "ChuckSpeedRPM")
        suggested_value: Recommended value
        confidence: Optimizer confidence (0-1)
        severity: "low", "medium", "high"
        reason: Human-readable reason
        analysis: Detailed analysis from LLM
        current_value: Current setpoint value
        episode_id: Episode that triggered suggestion
        anomaly_id: Related anomaly ID
        expected_reward: Predicted reward if accepted
        expires_in_hours: How long suggestion stays valid
    
    Returns:
        Database ID of saved suggestion
    """
    from datetime import datetime, timedelta
    
    query = '''
        INSERT INTO optimization_suggestions (
            equipment_id,
            target_parameter,
            current_value,
            suggested_value,
            reason,
            analysis,
            confidence,
            severity,
            episode_id,
            anomaly_id,
            expected_reward,
            expires_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    '''
    
    expires_at = datetime.now() + timedelta(hours=expires_in_hours)
    
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(query, (
        equipment_id,
        target_parameter,
        current_value,
        suggested_value,
        reason,
        analysis,
        confidence,
        severity,
        episode_id,
        anomaly_id,
        expected_reward,
        expires_at,
    ))
    suggestion_id = cursor.lastrowid
    conn.commit()
    cursor.close()
    conn.close()
    
    logger.info(
        f"Saved suggestion for {target_parameter}={suggested_value} "
        f"(ID={suggestion_id}, confidence={confidence:.2f})"
    )
    return suggestion_id


def get_pending_suggestions(
    equipment_id: str,
    limit: int = 10,
) -> List[Dict[str, Any]]:
    """
    Query pending suggestions for display in HMI.
    
    Returns:
        List of suggestion dicts with all fields
    """
    query = '''
        SELECT 
            id,
            target_parameter,
            current_value,
            suggested_value,
            confidence,
            severity,
            reason,
            analysis,
            expected_improvement,
            expected_reward,
            created_at,
            expires_at
        FROM optimization_suggestions
        WHERE equipment_id = %s
          AND status = 'pending'
          AND expires_at > NOW()
        ORDER BY confidence DESC, created_at DESC
        LIMIT %s
    '''
    
    try:
        conn = get_db_connection()
        if not conn:
            return []
        
        cursor = conn.cursor()
        cursor.execute(query, (equipment_id, limit))
        rows = cursor.fetchall()
        
        # Convert to list of dicts
        columns = [desc[0] for desc in cursor.description]
        suggestions = [dict(zip(columns, row)) for row in rows]
        
        cursor.close()
        conn.close()
        
        return suggestions
    except Exception as e:
        logger.error(f"Error fetching pending suggestions: {e}")
        return []


def accept_suggestion(
    suggestion_id: int,
    operator_comment: Optional[str] = None,
) -> None:
    """
    Mark suggestion as accepted by operator.
    
    Args:
        suggestion_id: Database ID of suggestion
        operator_comment: Optional operator note
    """
    query = '''
        UPDATE optimization_suggestions
        SET status = 'accepted',
            operator_comment = %s,
            accepted_at = NOW()
        WHERE id = %s
    '''
    
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(query, (operator_comment, suggestion_id))
    conn.commit()
    cursor.close()
    conn.close()
    
    logger.info(f"Suggestion {suggestion_id} marked as accepted")


def record_suggestion_outcome(
    suggestion_id: int,
    actual_reward: float,
    success: bool,
) -> None:
    """
    Record the actual outcome after implementing a suggestion.
    
    Enables learning:
    - Did the suggestion work as expected?
    - Was the predicted reward accurate?
    - Should we trust this type of suggestion more/less?
    
    Args:
        suggestion_id: Database ID of suggestion
        actual_reward: Measured reward after implementation
        success: Whether it improved performance as expected
    """
    query = '''
        UPDATE optimization_suggestions
        SET actual_reward = %s,
            success = %s,
            actual_improvement = actual_reward - (
                SELECT reward FROM optimization_episodes 
                WHERE episode_id = optimization_suggestions.episode_id
            )
        WHERE id = %s
    '''
    
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(query, (actual_reward, success, suggestion_id))
    conn.commit()
    cursor.close()
    conn.close()
    
    logger.info(f"Recorded outcome for suggestion {suggestion_id}: success={success}")


# Example usage workflow
if __name__ == "__main__":
    # 1. Load historical episodes from anomalies
    episodes = load_episodes_from_anomalies(
        equipment_id="Machine1",
        limit=200,
        days_back=30
    )
    
    # 2. Pre-train optimizer
    from .historical_pretraining import pretrain_optimizer
    optimizer = pretrain_optimizer(episodes)
    
    # 3. Save to database
    state_id = save_optimizer_state_to_db(optimizer, equipment_id="Machine1")
    print(f"Saved state ID: {state_id}")
    
    # 4. Later: load from database
    loaded_state = load_optimizer_state_from_db(equipment_id="Machine1")
    if loaded_state:
        print(f"Loaded state with {len(loaded_state['observations'])} observations")
