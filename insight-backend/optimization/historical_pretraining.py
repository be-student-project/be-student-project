"""
Historical Data Pre-Training for Bayesian Optimizer

This module generates synthetic or loads real historical episodes to 
"pre-train" the Bayesian optimizer before live optimization begins.

Benefits:
- Optimizer starts with knowledge instead of random exploration
- Reduces time to converge on good parameters
- Learns safe operating ranges from historical data
- Avoids repeating past failures

Usage:
    python -m optimization.historical_pretraining --episodes 100
"""

import os
import logging
import argparse
from typing import Dict, List, Optional, Tuple
from pathlib import Path
import json
import random

from .bayesian import create_optimizer, BayesianOptimizer
from .models import EpisodeResult, EpisodeMetrics
from .backend import DEFAULT_BASELINE_SETPOINTS, DEFAULT_SAFETY_LIMITS

logger = logging.getLogger("insight.optimization.pretraining")


def generate_synthetic_episode(
    setpoints: Dict[str, float],
    episode_id: int,
    add_noise: bool = True,
) -> EpisodeResult:
    """
    Generate a synthetic episode result based on heuristic rules.
    
    Simulates realistic relationships:
    - Higher ChuckSpeedRPM → higher throughput but more anomalies
    - Balanced belt speeds → lower defects
    - Extreme setpoints → worse performance
    
    Args:
        setpoints: Parameter configuration to simulate
        episode_id: Unique episode identifier
        add_noise: Whether to add realistic measurement noise
    
    Returns:
        Simulated EpisodeResult
    """
    # Base performance metrics
    throughput = 100.0
    anomaly_score = 1.0
    alarm_frac = 0.0
    scrap_frac = 0.0
    
    # ChuckSpeedRPM effect (sweet spot around 90-110)
    chuck_speed = setpoints.get("ChuckSpeedRPM", 100.0)
    if 90 <= chuck_speed <= 110:
        throughput += (chuck_speed - 90) * 2.0  # Reward mid-range
    else:
        # Penalty for extremes
        deviation = abs(chuck_speed - 100)
        anomaly_score += deviation * 0.05
        throughput -= deviation * 0.5
    
    # Belt balance effect
    belts = [
        setpoints.get("AxisInfeedNip", 50.0),
        setpoints.get("AxisSeparationNip", 50.0),
        setpoints.get("AxisWindingBelt", 50.0),
    ]
    belt_std = sum((b - 50.0) ** 2 for b in belts) ** 0.5
    if belt_std > 20:
        scrap_frac += 0.02 * (belt_std - 20)
    
    # Web sensor effect
    web1 = setpoints.get("Web1", 100.0)
    web2 = setpoints.get("Web2", 100.0)
    web_diff = abs(web1 - web2)
    if web_diff > 10:
        anomaly_score += web_diff * 0.1
        scrap_frac += 0.01
    
    # Dual mode effect
    dual_mode = setpoints.get("DualMode", 1.0)
    if dual_mode > 0.5:
        throughput *= 1.8  # Dual mode doubles throughput
    
    # Extreme parameter penalty
    for param, value in setpoints.items():
        if param in DEFAULT_SAFETY_LIMITS:
            limits = DEFAULT_SAFETY_LIMITS[param]
            if value < limits["min"] or value > limits["max"]:
                # Outside safe range
                anomaly_score += 10.0
                alarm_frac = 1.0
                scrap_frac += 0.5
    
    # Add realistic noise
    if add_noise:
        throughput += random.gauss(0, 5)
        anomaly_score += random.gauss(0, 0.5)
        anomaly_score = max(0.1, anomaly_score)
    
    # Clamp values
    throughput = max(0, throughput)
    alarm_frac = max(0, min(1, alarm_frac))
    scrap_frac = max(0, min(1, scrap_frac))
    
    metrics = EpisodeMetrics(
        throughput_per_minute=throughput,
        avg_anomaly_score=anomaly_score,
        max_anomaly_score=anomaly_score * 1.5,
        alarm_fraction=alarm_frac,
        scrap_fraction=scrap_frac,
        setpoint_change_penalty=0.0,
        extra={},
    )
    
    # Compute reward (simplified version)
    reward = throughput - (anomaly_score * 50) - (scrap_frac * 100)
    
    return EpisodeResult(
        episode_id=f"pretrain_{episode_id}",
        setpoints=setpoints,
        metrics=metrics,
        reward=reward,
        raw_trace=[],
    )


def load_episodes_from_database(
    limit: int = 100,
) -> List[EpisodeResult]:
    """
    Load historical episodes from MySQL database.
    
    Queries anomaly data and reconstructs episode results with:
    - Anomaly scores as metrics
    - Inferred setpoints from timestamps
    - Computed rewards based on severity
    
    Args:
        limit: Maximum number of episodes to load
    
    Returns:
        List of reconstructed EpisodeResults
    """
    # TODO: Implement database query
    # SELECT anomaly_id, equipment_id, anomaly_type, severity, 
    #        ratio_value, status, timestamp 
    # FROM anomalies 
    # WHERE equipment_id = 'Machine1'
    # ORDER BY timestamp DESC
    # LIMIT ?
    
    logger.warning("Database loading not yet implemented, using synthetic data")
    return []


def generate_historical_episodes(
    n_episodes: int = 100,
    parameter_bounds: Optional[Dict[str, Tuple[float, float]]] = None,
) -> List[EpisodeResult]:
    """
    Generate a realistic historical dataset using Latin Hypercube Sampling.
    
    Covers the parameter space efficiently with diverse configurations.
    
    Args:
        n_episodes: Number of episodes to generate
        parameter_bounds: Parameter bounds (uses safety limits if not provided)
    
    Returns:
        List of synthetic EpisodeResults
    """
    if parameter_bounds is None:
        parameter_bounds = {
            name: (limits["min"], limits["max"])
            for name, limits in DEFAULT_SAFETY_LIMITS.items()
        }
    
    episodes = []
    param_names = list(parameter_bounds.keys())
    
    # Latin Hypercube Sampling: divide each dimension into n_episodes bins
    # Sample one point from each bin for even coverage
    for i in range(n_episodes):
        setpoints = {}
        for param in param_names:
            low, high = parameter_bounds[param]
            # Sample from bin i
            bin_start = low + (high - low) * i / n_episodes
            bin_end = low + (high - low) * (i + 1) / n_episodes
            setpoints[param] = random.uniform(bin_start, bin_end)
        
        episode = generate_synthetic_episode(setpoints, i)
        episodes.append(episode)
        
        if (i + 1) % 20 == 0:
            logger.info(f"Generated {i + 1}/{n_episodes} episodes")
    
    return episodes


def pretrain_optimizer(
    episodes: List[EpisodeResult],
    parameter_bounds: Optional[Dict[str, Tuple[float, float]]] = None,
    state_path: str = "/tmp/bayesian_optimizer_pretrained.pkl",
) -> BayesianOptimizer:
    """
    Pre-train a Bayesian optimizer with historical episodes.
    
    Args:
        episodes: Historical or synthetic episodes
        parameter_bounds: Parameter bounds (inferred from episodes if not provided)
        state_path: Where to save the pre-trained state
    
    Returns:
        Pre-trained BayesianOptimizer ready for live optimization
    """
    if parameter_bounds is None:
        parameter_bounds = {
            name: (limits["min"], limits["max"])
            for name, limits in DEFAULT_SAFETY_LIMITS.items()
        }
    
    logger.info(f"Pre-training optimizer with {len(episodes)} historical episodes")
    
    # Create optimizer
    optimizer = create_optimizer(
        parameter_bounds=parameter_bounds,
        acq_func="EI",
        n_initial_points=0,  # Skip random exploration, use historical data
        state_path=state_path,
        adaptive_bounds=True,
        adaptive_acq_params=True,
        adaptive_reward_weights=True,
    )
    
    # Feed historical data
    for i, episode in enumerate(episodes):
        optimizer.tell_episode(episode)
        
        if (i + 1) % 20 == 0:
            best_params, best_reward = optimizer.get_best()
            logger.info(
                f"Processed {i + 1}/{len(episodes)} episodes, best_reward={best_reward:.2f}"
            )
    
    # Save pre-trained state
    optimizer.save_state()
    
    # Report results
    best_params, best_reward = optimizer.get_best()
    logger.info("=" * 60)
    logger.info("Pre-training Complete!")
    logger.info(f"Episodes processed: {len(episodes)}")
    logger.info(f"Best reward found: {best_reward:.4f}")
    logger.info(f"Best configuration: {best_params}")
    logger.info(f"Learned bounds: {optimizer.adaptive_bounds}")
    logger.info(f"State saved to: {state_path}")
    logger.info("=" * 60)
    
    return optimizer


def export_training_data(
    episodes: List[EpisodeResult],
    output_path: str = "/tmp/training_episodes.json",
) -> None:
    """
    Export episodes to JSON for analysis or sharing.
    
    Args:
        episodes: Episodes to export
        output_path: Output JSON file path
    """
    data = []
    for ep in episodes:
        data.append({
            "episode_id": ep.episode_id,
            "setpoints": ep.setpoints,
            "reward": ep.reward,
            "metrics": {
                "throughput": ep.metrics.throughput_per_minute,
                "anomaly_score": ep.metrics.avg_anomaly_score,
                "alarm_fraction": ep.metrics.alarm_fraction,
                "scrap_fraction": ep.metrics.scrap_fraction,
            }
        })
    
    with open(output_path, "w") as f:
        json.dump(data, f, indent=2)
    
    logger.info(f"Exported {len(episodes)} episodes to {output_path}")


def main():
    """CLI for pre-training the optimizer."""
    parser = argparse.ArgumentParser(
        description="Pre-train Bayesian optimizer with historical data"
    )
    parser.add_argument(
        "--episodes",
        type=int,
        default=100,
        help="Number of synthetic episodes to generate (default: 100)"
    )
    parser.add_argument(
        "--from-database",
        action="store_true",
        help="Load episodes from MySQL database instead of generating synthetic"
    )
    parser.add_argument(
        "--state-path",
        type=str,
        default="/tmp/bayesian_optimizer_pretrained.pkl",
        help="Where to save the pre-trained optimizer state"
    )
    parser.add_argument(
        "--export-json",
        type=str,
        help="Export training data to JSON file"
    )
    
    args = parser.parse_args()
    
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    
    # Load or generate episodes
    if args.from_database:
        logger.info("Loading episodes from database...")
        episodes = load_episodes_from_database(limit=args.episodes)
        if not episodes:
            logger.warning("No database episodes found, falling back to synthetic")
            episodes = generate_historical_episodes(args.episodes)
    else:
        logger.info(f"Generating {args.episodes} synthetic episodes...")
        episodes = generate_historical_episodes(args.episodes)
    
    # Export if requested
    if args.export_json:
        export_training_data(episodes, args.export_json)
    
    # Pre-train optimizer
    optimizer = pretrain_optimizer(episodes, state_path=args.state_path)
    
    logger.info(f"\nTo use this pre-trained state, set:")
    logger.info(f"  export OPTIMIZATION_STATE_PATH={args.state_path}")
    logger.info(f"Then restart the optimization runner.")


if __name__ == "__main__":
    main()
