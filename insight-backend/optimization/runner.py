"""
Episode runner and reward computation for optimization.

The episode runner coordinates applying a set of machine setpoints,
waiting for the system to respond, measuring relevant performance
and stability metrics, and converting them into a scalar reward.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Dict, Callable, Optional, Any

from .models import EpisodeMetrics, EpisodeResult
from .reward import compute_reward as compute_reward_v2


@dataclass
class RewardConfig:
    """
    Configuration for the reward function used in optimization.

    Attributes
    ----------
    throughput_weight :
        Positive weight applied to normalized throughput.
    anomaly_weight :
        Negative weight applied to normalized anomaly score.
    scrap_weight :
        Negative weight applied to scrap rate.
    alarm_weight :
        Negative weight applied to alarm fraction.
    change_penalty_weight :
        Negative weight applied to setpoint change penalty.
    throughput_target :
        Reference throughput used to normalize throughput values.
    anomaly_ref :
        Reference anomaly score used for normalization.
    """

    throughput_weight: float = 1.0
    anomaly_weight: float = 1.0
    scrap_weight: float = 2.0
    alarm_weight: float = 1.5
    change_penalty_weight: float = 0.5
    throughput_target: float = 100.0
    anomaly_ref: float = 1.0


def _safe_div(num: float, den: float) -> float:
    """
    Compute num / den with protection against division by zero.

    Returns zero when the denominator is zero or negative.
    """
    if den <= 0.0:
        return 0.0
    return num / den


def compute_reward(metrics: EpisodeMetrics, cfg: RewardConfig) -> float:
    """
    Compute a scalar reward from episode metrics using RewardConfig.

    This is a legacy interface. For new code, prefer using
    reward.compute_reward() with explicit parameters.

    Parameters
    ----------
    metrics :
        EpisodeMetrics instance for the episode.
    cfg :
        RewardConfig instance specifying weights and normalization.

    Returns
    -------
    float
        Scalar reward value where larger values indicate better overall
        performance.
    """
    throughput_term = _safe_div(metrics.throughput_per_minute, cfg.throughput_target)
    anomaly_term = _safe_div(metrics.avg_anomaly_score, cfg.anomaly_ref)

    reward = 0.0
    reward += cfg.throughput_weight * throughput_term
    reward -= cfg.anomaly_weight * anomaly_term
    reward -= cfg.scrap_weight * metrics.scrap_fraction
    reward -= cfg.alarm_weight * metrics.alarm_fraction
    reward -= cfg.change_penalty_weight * metrics.setpoint_change_penalty
    return reward


def default_measurement_backend(
    setpoints: Dict[str, float],
    episode_duration_s: float,
    context: Optional[Dict[str, Any]] = None,
) -> EpisodeMetrics:
    """
    Default measurement backend that must be replaced with a real one.

    This function is responsible for applying the setpoints to the
    simulator or live system, waiting for the configured duration, and
    returning aggregated metrics computed over that interval.

    For a real implementation, use backend.OpcuaEpisodeBackend or
    the async run_episode.run_episode() function instead.
    """
    raise NotImplementedError(
        "default_measurement_backend must be replaced with an implementation "
        "that talks to the simulator or database to compute EpisodeMetrics. "
        "Consider using backend.OpcuaEpisodeBackend or run_episode.run_episode()."
    )


def run_episode(
    setpoints: Dict[str, float],
    episode_duration_s: float,
    reward_config: RewardConfig,
    measurement_backend: Callable[
        [Dict[str, float], float, Optional[Dict[str, Any]]], EpisodeMetrics
    ] = default_measurement_backend,
    context: Optional[Dict[str, Any]] = None,
) -> EpisodeResult:
    """
    Run a single optimization episode and compute its reward.

    The function delegates the system interaction to the provided
    measurement_backend. That backend is expected to apply the
    setpoints, wait for episode_duration_s seconds, query relevant
    telemetry and anomaly scores, and return an EpisodeMetrics
    instance summarizing the behavior.

    For async execution with OPC UA integration, consider using
    run_episode.run_episode() instead.

    Parameters
    ----------
    setpoints :
        Dictionary of control values to apply during this episode.
        Keys should match the simulator or PLC parameter names, for
        example "ChuckSpeedRPM" or "AxisInfeedNip".
    episode_duration_s :
        Target duration of the episode in seconds. The backend may
        implement this as a blocking wait or as a time window used
        when aggregating metrics from historical data.
    reward_config :
        RewardConfig instance describing how to convert metrics into
        a scalar reward.
    measurement_backend :
        Callable that applies setpoints and returns EpisodeMetrics.
        A custom implementation must be provided by the caller.
    context :
        Optional context dictionary that can be used by the backend
        to pass connection handles or additional configuration.

    Returns
    -------
    EpisodeResult
        EpisodeResult containing the input setpoints, collected
        metrics, and final reward.
    """
    episode_id = str(uuid.uuid4())[:8]
    start_wall = time.time()
    metrics = measurement_backend(setpoints, episode_duration_s, context)
    elapsed = time.time() - start_wall

    reward = compute_reward(metrics, reward_config)

    if metrics.extra is None:
        metrics.extra = {}
    metrics.extra.setdefault("episode_wall_seconds", elapsed)

    return EpisodeResult(
        episode_id=episode_id,
        setpoints=setpoints,
        metrics=metrics,
        reward=reward,
        raw_trace=None,
    )
