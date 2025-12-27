"""
Automatic database logging for optimization runner.

This module adds database persistence hooks to the optimization loop.
Automatically saves:
- Episodes after completion
- Suggestions when generated
- Optimizer state periodically

Usage:
    from optimization.database_logger import OptimizationLogger
    
    logger = OptimizationLogger(equipment_id="Machine1")
    
    # After running episode
    logger.log_episode(episode_result, episode_number=5, optimizer_obs=12)
    
    # After generating suggestion
    logger.log_suggestion(
        target_param="ChuckSpeedRPM",
        suggested_value=105.3,
        confidence=0.85,
        ...
    )
    
    # Save optimizer state
    logger.save_optimizer_state(optimizer)
"""

import logging
from typing import Dict, List, Optional, Any
from datetime import datetime

from .models import EpisodeResult
from .bayesian import BayesianOptimizer

logger = logging.getLogger("insight.optimization.db_logger")


class OptimizationLogger:
    """
    Handles automatic logging of optimization data to database.
    
    Wraps database_integration functions with error handling and batching.
    """
    
    def __init__(
        self,
        equipment_id: str = "Machine1",
        enabled: bool = True,
        batch_size: int = 10,
    ):
        """
        Initialize database logger.
        
        Args:
            equipment_id: Equipment identifier
            enabled: Whether logging is active (disable for testing)
            batch_size: Buffer this many episodes before bulk insert
        """
        self.equipment_id = equipment_id
        self.enabled = enabled
        self.batch_size = batch_size
        
        # Episode buffer for batch inserts
        self._episode_buffer: List[tuple] = []
        
        # Statistics
        self.episodes_logged = 0
        self.suggestions_logged = 0
        self.states_saved = 0
        self.errors = 0
        
        if self.enabled:
            logger.info(f"Database logging enabled for {equipment_id}")
        else:
            logger.warning(f"Database logging DISABLED for {equipment_id}")
    
    def log_episode(
        self,
        episode: EpisodeResult,
        episode_number: Optional[int] = None,
        optimizer_observations: Optional[int] = None,
        exploration_mode: Optional[str] = None,
    ) -> bool:
        """
        Log episode result to database.
        
        Args:
            episode: EpisodeResult to log
            episode_number: Sequential episode counter
            optimizer_observations: How many observations optimizer has seen
            exploration_mode: "random", "bayesian", etc.
        
        Returns:
            True if logged successfully
        """
        if not self.enabled:
            return False
        
        try:
            from .database_integration import archive_episode_to_db
            
            archive_episode_to_db(
                episode=episode,
                equipment_id=self.equipment_id,
                episode_number=episode_number,
                optimizer_observations=optimizer_observations,
            )
            
            self.episodes_logged += 1
            
            if self.episodes_logged % 10 == 0:
                logger.info(f"✅ Logged {self.episodes_logged} episodes to database")
            
            return True
            
        except Exception as e:
            self.errors += 1
            logger.error(f"Failed to log episode to database: {e}")
            return False
    
    def log_suggestion(
        self,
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
        expected_reward_std: Optional[float] = None,
    ) -> Optional[int]:
        """
        Log optimization suggestion to database.
        
        Returns:
            Database ID of suggestion, or None if failed
        """
        if not self.enabled:
            return None
        
        # Validate required fields
        if suggested_value is None:
            logger.warning(
                f"Skipping suggestion for {target_parameter}: suggested_value is None"
            )
            return None
        
        if not target_parameter:
            logger.warning("Skipping suggestion: target_parameter is empty")
            return None
        
        try:
            from .database_integration import save_suggestion_to_db
            
            suggestion_id = save_suggestion_to_db(
                equipment_id=self.equipment_id,
                target_parameter=target_parameter,
                suggested_value=suggested_value,
                confidence=confidence,
                severity=severity,
                reason=reason,
                analysis=analysis,
                current_value=current_value,
                episode_id=episode_id,
                anomaly_id=anomaly_id,
                expected_reward=expected_reward,
            )
            
            self.suggestions_logged += 1
            logger.info(
                f"✅ Saved suggestion #{suggestion_id}: "
                f"{target_parameter}={suggested_value} (confidence={confidence:.2f})"
            )
            
            return suggestion_id
            
        except Exception as e:
            self.errors += 1
            logger.error(f"Failed to log suggestion to database: {e}")
            return None
    
    def save_optimizer_state(
        self,
        optimizer: BayesianOptimizer,
        notes: Optional[str] = None,
    ) -> Optional[int]:
        """
        Save full optimizer state to database.
        
        Args:
            optimizer: BayesianOptimizer instance
            notes: Optional description
        
        Returns:
            Database ID of saved state, or None if failed
        """
        if not self.enabled:
            return None
        
        try:
            from .database_integration import save_optimizer_state_to_db
            
            metadata = {
                "episodes_logged": self.episodes_logged,
                "suggestions_logged": self.suggestions_logged,
                "timestamp": datetime.now().isoformat(),
            }
            
            if notes:
                metadata["notes"] = notes
            
            state_id = save_optimizer_state_to_db(
                optimizer=optimizer,
                equipment_id=self.equipment_id,
                metadata=metadata,
            )
            
            self.states_saved += 1
            
            best_params, best_reward = optimizer.get_best()
            logger.info(
                f"✅ Saved optimizer state #{state_id}: "
                f"{optimizer.n_observations} obs, best_reward={best_reward:.2f}"
            )
            
            return state_id
            
        except Exception as e:
            self.errors += 1
            logger.error(f"Failed to save optimizer state to database: {e}")
            return None
    
    def get_statistics(self) -> Dict[str, int]:
        """Get logging statistics."""
        return {
            "episodes_logged": self.episodes_logged,
            "suggestions_logged": self.suggestions_logged,
            "states_saved": self.states_saved,
            "errors": self.errors,
        }


# Global logger instance (created by optimization runner)
_global_logger: Optional[OptimizationLogger] = None


def get_logger(equipment_id: str = "Machine1") -> OptimizationLogger:
    """Get or create global optimization logger."""
    global _global_logger
    
    if _global_logger is None or _global_logger.equipment_id != equipment_id:
        import os
        enabled = os.getenv("OPTIMIZATION_DB_LOGGING", "true").lower() in ("true", "1", "on")
        _global_logger = OptimizationLogger(equipment_id=equipment_id, enabled=enabled)
    
    return _global_logger
