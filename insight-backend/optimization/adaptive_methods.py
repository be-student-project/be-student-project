"""
Adaptive learning methods for Bayesian optimization.

This module contains the adaptive mechanisms that learn from episode history:
- Adaptive bounds discovery
- Dynamic reward weight tuning
- Acquisition parameter adaptation
"""

from __future__ import annotations

import logging
from typing import Dict, List, Tuple, Optional, Any

import numpy as np

from .models import EpisodeResult, EpisodeMetrics

logger = logging.getLogger("insight.optimization.adaptive")


def adapt_bounds(
    observations: List[Tuple[Dict[str, float], float]],
    parameter_names: List[str],
    initial_bounds: Dict[str, Tuple[float, float]],
    expansion_factor: float = 1.15,
) -> Dict[str, Tuple[float, float]]:
    """
    Adapt parameter bounds based on observed safe and successful operating ranges.
    Expands bounds around regions with good rewards while respecting safety limits.
    
    Args:
        observations: List of (params, reward) tuples
        parameter_names: List of parameter names to adapt
        initial_bounds: Initial/safety bounds (hard constraints)
        expansion_factor: How much to expand around successful region (1.15 = 15% wider)
        
    Returns:
        Updated adaptive bounds
    """
    if len(observations) < 10:
        return dict(initial_bounds)
    
    # Get top 25% performing configurations
    sorted_obs = sorted(observations, key=lambda x: x[1], reverse=True)
    top_quartile = sorted_obs[:max(1, len(sorted_obs) // 4)]
    
    adaptive_bounds = {}
    
    for param_name in parameter_names:
        # Extract values for this parameter from top performers
        top_values = [obs[0][param_name] for obs in top_quartile]
        
        if not top_values:
            adaptive_bounds[param_name] = initial_bounds[param_name]
            continue
        
        # Calculate statistics
        min_val = min(top_values)
        max_val = max(top_values)
        range_val = max_val - min_val
        
        # Expand bounds around successful region
        expansion = range_val * (expansion_factor - 1.0) / 2.0
        new_min = min_val - expansion
        new_max = max_val + expansion
        
        # Respect initial safety limits (hard constraints)
        initial_min, initial_max = initial_bounds[param_name]
        new_min = max(new_min, initial_min)
        new_max = min(new_max, initial_max)
        
        # Update adaptive bounds
        old_bounds = initial_bounds[param_name]
        adaptive_bounds[param_name] = (round(new_min, 2), round(new_max, 2))
        
        if adaptive_bounds[param_name] != old_bounds:
            logger.info(
                "Adapted bounds for %s: %s -> %s (from %d top observations)",
                param_name, old_bounds, adaptive_bounds[param_name], len(top_values)
            )
    
    return adaptive_bounds


def adapt_acquisition_params(
    observations: List[Tuple[Dict[str, float], float]],
    best_reward: float,
    acq_func: str,
    current_params: Dict[str, float],
) -> Dict[str, float]:
    """
    Adapt acquisition function parameters based on optimization progress.
    Increases exploration when stuck, reduces when converging.
    
    Args:
        observations: List of (params, reward) tuples
        best_reward: Current best reward found
        acq_func: Acquisition function type ("EI", "PI", "LCB")
        current_params: Current acquisition parameters
        
    Returns:
        Updated acquisition parameters
    """
    if len(observations) < 10:
        return dict(current_params)
    
    # Get recent reward trend
    recent_count = min(10, len(observations))
    recent_rewards = [r for _, r in observations[-recent_count:]]
    
    new_params = dict(current_params)
    
    # Calculate improvement rate
    if len(recent_rewards) >= 2:
        improvements = [
            recent_rewards[i] - recent_rewards[i-1] 
            for i in range(1, len(recent_rewards))
        ]
        avg_improvement = np.mean(improvements)
        improvement_std = np.std(improvements)
        
        # If stuck (low improvement), increase exploration
        if abs(avg_improvement) < 0.01 * abs(best_reward) and improvement_std < 0.05:
            # Increase xi for more exploration
            if acq_func in ("EI", "PI"):
                current_xi = current_params.get("xi", 0.01)
                new_xi = min(0.1, current_xi * 1.5)
                if new_xi != current_xi:
                    new_params["xi"] = new_xi
                    logger.info(
                        "Increased exploration: xi %.4f -> %.4f (convergence detected)",
                        current_xi, new_xi
                    )
        # If improving well, focus exploitation
        elif avg_improvement > 0.05 * abs(best_reward):
            if acq_func in ("EI", "PI"):
                current_xi = current_params.get("xi", 0.01)
                new_xi = max(0.001, current_xi * 0.8)
                if new_xi != current_xi:
                    new_params["xi"] = new_xi
                    logger.info(
                        "Increased exploitation: xi %.4f -> %.4f (good progress)",
                        current_xi, new_xi
                    )
    
    return new_params


def adapt_reward_weights(
    episode_history: List[EpisodeResult],
    current_weights: Dict[str, float],
) -> Dict[str, float]:
    """
    Adapt reward function weights based on observed metric patterns.
    Balances objectives based on what's limiting performance.
    
    Args:
        episode_history: List of EpisodeResult objects
        current_weights: Current reward weights
        
    Returns:
        Updated reward weights
    """
    if len(episode_history) < 10:
        return dict(current_weights)
    
    # Get recent episodes for analysis
    recent_count = min(20, len(episode_history))
    recent_episodes = episode_history[-recent_count:]
    
    # Analyze metric patterns
    metrics_list = [ep.metrics for ep in recent_episodes]
    
    avg_anomaly = np.mean([m.avg_anomaly_score for m in metrics_list])
    avg_alarm = np.mean([m.alarm_fraction for m in metrics_list])
    avg_scrap = np.mean([m.scrap_fraction for m in metrics_list])
    avg_throughput = np.mean([m.throughput_per_minute for m in metrics_list])
    
    # Get best episode metrics for reference
    best_ep = max(recent_episodes, key=lambda e: e.reward)
    target_anomaly = best_ep.metrics.avg_anomaly_score
    target_throughput = best_ep.metrics.throughput_per_minute
    
    # Create new weights dict
    new_weights = dict(current_weights)
    updates = {}
    
    # If anomaly is consistently high, increase its weight
    if avg_anomaly > 0.7 and avg_anomaly > target_anomaly * 1.5:
        updated = min(5.0, new_weights["anomaly"] * 1.2)
        if updated != new_weights["anomaly"]:
            updates["anomaly"] = updated
    # If anomaly is well controlled, reduce weight to focus on throughput
    elif avg_anomaly < 0.3 and target_anomaly < 0.3:
        updated = max(0.5, new_weights["anomaly"] * 0.9)
        if updated != new_weights["anomaly"]:
            updates["anomaly"] = updated
    
    # If alarms are frequent, increase focus
    if avg_alarm > 0.15:
        updated = min(4.0, new_weights["alarm"] * 1.2)
        if updated != new_weights["alarm"]:
            updates["alarm"] = updated
    elif avg_alarm < 0.05:
        updated = max(0.5, new_weights["alarm"] * 0.9)
        if updated != new_weights["alarm"]:
            updates["alarm"] = updated
    
    # If throughput is low, increase its importance
    if target_throughput > 0 and avg_throughput < target_throughput * 0.8:
        updated = min(3.0, new_weights["throughput"] * 1.15)
        if updated != new_weights["throughput"]:
            updates["throughput"] = updated
    
    # Apply updates
    if updates:
        for key, new_val in updates.items():
            old_val = new_weights[key]
            new_weights[key] = round(new_val, 3)
            logger.info(
                "Adapted reward weight '%s': %.3f -> %.3f",
                key, old_val, new_weights[key]
            )
        logger.info("Current reward weights: %s", new_weights)
    
    return new_weights


def get_safe_operating_range(
    observations: List[Tuple[Dict[str, float], float]],
    parameter_names: List[str],
    adaptive_bounds: Dict[str, Tuple[float, float]],
) -> Dict[str, Dict[str, float]]:
    """
    Get the observed safe operating range for each parameter.
    
    Args:
        observations: List of (params, reward) tuples
        parameter_names: List of parameter names
        adaptive_bounds: Current adaptive bounds
        
    Returns:
        Dict mapping param names to statistics
    """
    ranges = {}
    
    for param_name in parameter_names:
        values = [obs[0][param_name] for obs in observations]
        
        if values:
            ranges[param_name] = {
                "min": round(float(np.min(values)), 2),
                "max": round(float(np.max(values)), 2),
                "mean": round(float(np.mean(values)), 2),
                "std": round(float(np.std(values)), 2),
                "safe_min": adaptive_bounds[param_name][0],
                "safe_max": adaptive_bounds[param_name][1],
            }
    
    return ranges


def get_metric_statistics(episode_history: List[EpisodeResult]) -> Dict[str, Any]:
    """
    Get statistics about observed metrics across all episodes.
    
    Args:
        episode_history: List of EpisodeResult objects
        
    Returns:
        Dict with aggregated metric statistics
    """
    if not episode_history:
        return {}
    
    metrics_list = [ep.metrics for ep in episode_history]
    
    return {
        "throughput": {
            "mean": float(np.mean([m.throughput_per_minute for m in metrics_list])),
            "std": float(np.std([m.throughput_per_minute for m in metrics_list])),
            "best": float(max([m.throughput_per_minute for m in metrics_list])),
        },
        "anomaly_score": {
            "mean": float(np.mean([m.avg_anomaly_score for m in metrics_list])),
            "std": float(np.std([m.avg_anomaly_score for m in metrics_list])),
            "best": float(min([m.avg_anomaly_score for m in metrics_list])),
        },
        "alarm_fraction": {
            "mean": float(np.mean([m.alarm_fraction for m in metrics_list])),
            "std": float(np.std([m.alarm_fraction for m in metrics_list])),
            "best": float(min([m.alarm_fraction for m in metrics_list])),
        },
        "scrap_fraction": {
            "mean": float(np.mean([m.scrap_fraction for m in metrics_list])),
            "std": float(np.std([m.scrap_fraction for m in metrics_list])),
            "best": float(min([m.scrap_fraction for m in metrics_list])),
        },
    }


def infer_bounds_from_safety_limits(
    safety_limits: Dict[str, Dict[str, float]],
    margin_factor: float = 0.9,
) -> Dict[str, Tuple[float, float]]:
    """
    Infer initial optimization bounds from safety limits.
    Provides a safer initial search space within the hard safety limits.
    
    Args:
        safety_limits: Dict mapping param names to {"min": X, "max": Y}
        margin_factor: Factor to shrink initial bounds (0.9 = 10% margin)
        
    Returns:
        Dict mapping param names to (min, max) tuples
    """
    bounds = {}
    
    for param, limits in safety_limits.items():
        min_val = limits["min"]
        max_val = limits["max"]
        range_val = max_val - min_val
        margin = range_val * (1.0 - margin_factor) / 2.0
        
        bounds[param] = (
            round(min_val + margin, 2),
            round(max_val - margin, 2),
        )
    
    logger.info(
        "Inferred optimization bounds with %.1f%% margin: %s",
        (1.0 - margin_factor) * 100,
        bounds,
    )
    return bounds
