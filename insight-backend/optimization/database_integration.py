"""
Database integration for historical episode loading and optimizer state persistence.

This module provides functions to:
1. Load historical episodes from MySQL anomalies table
2. Save/load optimizer states to database
3. Query episode performance metrics
4. Transfer learning between equipment
"""

import logging
from typing import List, Dict, Optional, Any
from datetime import datetime
import json
import pickle

from sqlalchemy import text
from .models import EpisodeResult
from .bayesian import BayesianOptimizer

from database.connection import get_engine

logger = logging.getLogger("insight.optimization.database")


def load_episodes_from_anomalies(
    equipment_id: str = "Machine1",
    limit: int = 100,
    days_back: int = 30,
    min_severity: int = 2,
) -> List[EpisodeResult]:
    """
    Load historical episodes from anomalies table.
    """
    # NOTE: This function is a template for loading historical data
    # Currently returns empty list - implement actual database query when needed

    logger.warning("Database query not implemented, returning empty list")
    return []


def estimate_throughput(anomaly_row: Dict[str, Any]) -> float:
    """
    Estimate throughput from anomaly data.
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
    """
    # NOTE: This function is a template for historical setpoint retrieval

    # Fallback: return baseline
    # (Assuming DEFAULT_BASELINE_SETPOINTS is available in backend)
    # from .backend import DEFAULT_BASELINE_SETPOINTS
    # For now just log
    logger.debug(f"Using baseline setpoints for {timestamp} (historical query not implemented)")
    return {}


def save_optimizer_state_to_db(
    optimizer: BayesianOptimizer,
    equipment_id: str = "Machine1",
    metadata: Optional[Dict[str, Any]] = None,
) -> int:
    """
    Save optimizer state to database for persistent storage.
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

    query = text('''
        INSERT INTO optimizer_states (
            equipment_id,
            state_blob,
            n_observations,
            n_episodes,
            best_reward,
            best_params,
            adaptive_bounds,
            notes
        ) VALUES (
            :equipment_id, :state_blob, :n_obs, :n_eps, 
            :best_reward, :best_params, :adaptive_bounds, :notes
        )
    ''')

    notes = json.dumps(metadata) if metadata else None

    params = {
        "equipment_id": equipment_id,
        "state_blob": state_blob,
        "n_obs": optimizer.n_observations,
        "n_eps": len(optimizer._episode_history),
        "best_reward": best_reward,
        "best_params": json.dumps(best_params),
        "adaptive_bounds": json.dumps(optimizer.adaptive_bounds) if hasattr(optimizer, 'adaptive_bounds') else None,
        "notes": notes,
    }

    with get_engine().begin() as conn:
        result = conn.execute(query, params)
        state_id = result.lastrowid

    logger.info(f"Saved optimizer state to database (ID={state_id})")
    return int(state_id)


def load_optimizer_state_from_db(
    equipment_id: str = "Machine1",
    state_id: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """
    Load optimizer state from database.
    """
    if state_id:
        query = text('''
            SELECT state_blob 
            FROM optimizer_states 
            WHERE id = :state_id AND equipment_id = :equipment_id
        ''')
        params = {"state_id": state_id, "equipment_id": equipment_id}
    else:
        query = text('''
            SELECT state_blob
            FROM optimizer_states
            WHERE equipment_id = :equipment_id
            ORDER BY created_at DESC
            LIMIT 1
        ''')
        params = {"equipment_id": equipment_id}

    with get_engine().connect() as conn:
        row = conn.execute(query, params).fetchone()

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
    """
    # TODO: Implement statistics query using text() and params
    return {
        "total_episodes": 0,
        "avg_anomaly_score": 0.0,
        "critical_count": 0,
        "top_anomaly_types": [],
    }


def create_database_schema():
    """
    Deprecated: Use database_schema.py module instead.
    """
    from .database_schema import create_schema
    with get_engine().begin() as conn:
        create_schema(conn)


def archive_episode_to_db(
    episode: EpisodeResult,
    equipment_id: str = "Machine1",
    episode_number: Optional[int] = None,
    optimizer_observations: Optional[int] = None,
):
    """
    Save a complete episode result to database for future training.
    """
    query = text('''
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
        ) VALUES (
            :equipment_id, :episode_id, :setpoints, :reward,
            :throughput, :avg_anomaly, :max_anomaly, :alarm_frac,
            :scrap_frac, :penalty, :ep_num, :opt_obs, :extra
        )
    ''')

    params = {
        "equipment_id": equipment_id,
        "episode_id": episode.episode_id,
        "setpoints": json.dumps(episode.setpoints),
        "reward": episode.reward,
        "throughput": episode.metrics.throughput_per_minute,
        "avg_anomaly": episode.metrics.avg_anomaly_score,
        "max_anomaly": episode.metrics.max_anomaly_score,
        "alarm_frac": episode.metrics.alarm_fraction,
        "scrap_frac": episode.metrics.scrap_fraction,
        "penalty": episode.metrics.setpoint_change_penalty,
        "ep_num": episode_number,
        "opt_obs": optimizer_observations,
        "extra": json.dumps(episode.metrics.extra),
    }

    with get_engine().begin() as conn:
        result = conn.execute(query, params)
        episode_db_id = result.lastrowid

    logger.info(f"Archived episode {episode.episode_id} to database (ID={episode_db_id})")
    return int(episode_db_id)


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
    """
    from datetime import datetime, timedelta

    query = text('''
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
        ) VALUES (
            :equipment_id, :target_param, :curr_val, :sugg_val,
            :reason, :analysis, :confidence, :severity,
            :episode_id, :anomaly_id, :exp_reward, :expires_at
        )
    ''')

    expires_at = datetime.now() + timedelta(hours=expires_in_hours)

    params = {
        "equipment_id": equipment_id,
        "target_param": target_parameter,
        "curr_val": current_value,
        "sugg_val": suggested_value,
        "reason": reason,
        "analysis": analysis,
        "confidence": confidence,
        "severity": severity,
        "episode_id": episode_id,
        "anomaly_id": anomaly_id,
        "exp_reward": expected_reward,
        "expires_at": expires_at,
    }

    with get_engine().begin() as conn:
        result = conn.execute(query, params)
        suggestion_id = result.lastrowid

    logger.info(
        f"Saved suggestion for {target_parameter}={suggested_value} "
        f"(ID={suggestion_id}, confidence={confidence:.2f})"
    )
    return int(suggestion_id)


def get_pending_suggestions(
    equipment_id: str,
    limit: int = 10,
) -> List[Dict[str, Any]]:
    """
    Query pending suggestions for display in HMI.
    """
    query = text('''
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
        WHERE equipment_id = :equipment_id
          AND status = 'pending'
          AND expires_at > NOW()
        ORDER BY confidence DESC, created_at DESC
        LIMIT :limit
    ''')

    try:
        with get_engine().connect() as conn:
            result = conn.execute(query, {"equipment_id": equipment_id, "limit": limit})
            # Convert mappings to dicts
            suggestions = [dict(row) for row in result.mappings().all()]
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
    """
    query = text('''
        UPDATE optimization_suggestions
        SET status = 'accepted',
            operator_comment = :comment,
            accepted_at = NOW()
        WHERE id = :id
    ''')

    with get_engine().begin() as conn:
        conn.execute(query, {"comment": operator_comment, "id": suggestion_id})

    logger.info(f"Suggestion {suggestion_id} marked as accepted")


def record_suggestion_outcome(
    suggestion_id: int,
    actual_reward: float,
    success: bool,
) -> None:
    """
    Record the actual outcome after implementing a suggestion.
    """
    query = text('''
        UPDATE optimization_suggestions
        SET actual_reward = :actual_reward,
            success = :success,
            actual_improvement = actual_reward - (
                SELECT reward FROM optimization_episodes 
                WHERE episode_id = optimization_suggestions.episode_id
                LIMIT 1
            )
        WHERE id = :id
    ''')

    with get_engine().begin() as conn:
        conn.execute(query, {
            "actual_reward": actual_reward,
            "success": success,
            "id": suggestion_id
        })

    logger.info(f"Recorded outcome for suggestion {suggestion_id}: success={success}")


if __name__ == "__main__":
    # Test block
    episodes = load_episodes_from_anomalies(equipment_id="Machine1")
    print("Optimization integration test completed (stub)")