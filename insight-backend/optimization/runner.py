"""
Episode runner and reward computation for optimization.

The episode runner coordinates applying a set of machine setpoints,
waiting for the system to respond, measuring relevant performance
and stability metrics, and converting them into a scalar reward.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Dict, Callable, Optional, Any

from .models import EpisodeMetrics, EpisodeResult


@dataclass
class RewardConfig:
    """
    Configuration for the reward function used in optimization.

    Attributes
    ----------
    throughput_weight :
        Positive weight applied to normalized throughput.
    energy_weight :
        Negative weight applied to normalized energy per unit. Higher
        energy_per_unit reduces the reward.
    scrap_weight :
        Negative weight applied to scrap rate. Higher scrap_rate reduces
        the reward.
    anomaly_mean_weight :
        Negative weight applied to normalized anomaly_score_mean.
    anomaly_violation_weight :
        Negative weight applied to anomaly_violation_fraction, penalizing
        episodes where the anomaly score spends more time above the
        anomaly threshold.
    throughput_target :
        Reference throughput used to normalize throughput values. This
        can be based on current average performance or nameplate capacity.
    energy_target :
        Reference energy per unit used to normalize energy_per_unit.
    anomaly_ref :
        Reference anomaly score used for normalization. Typically a
        value near the anomaly threshold used by the detector.
    """

    throughput_weight: float = 1.0
    energy_weight: float = 0.3
    scrap_weight: float = 2.0
    anomaly_mean_weight: float = 1.0
    anomaly_violation_weight: float = 1.0
    throughput_target: float = 1.0
    energy_target: float = 1.0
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
    Compute a scalar reward from episode metrics.

    The reward is constructed as a weighted sum of normalized terms that
    reflect production throughput, energy efficiency, scrap, and anomaly
    behavior. Positive contributions come from throughput; negative
    contributions come from energy usage, scrap, and anomaly signals.

    The exact weights and reference values should be tuned to the
    current machine and business objectives.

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
    throughput_term = _safe_div(metrics.throughput, cfg.throughput_target)
    energy_term = _safe_div(metrics.energy_per_unit, cfg.energy_target)
    anomaly_mean_term = _safe_div(metrics.anomaly_score_mean, cfg.anomaly_ref)

    reward = 0.0
    reward += cfg.throughput_weight * throughput_term
    reward -= cfg.energy_weight * energy_term
    reward -= cfg.scrap_weight * metrics.scrap_rate
    reward -= cfg.anomaly_mean_weight * anomaly_mean_term
    reward -= cfg.anomaly_violation_weight * metrics.anomaly_violation_fraction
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

    The implementation must be provided by the caller based on the
    available simulator API or database queries. This stub raises
    NotImplementedError to highlight the integration point.
    """
    raise NotImplementedError(
        "default_measurement_backend must be replaced with an implementation "
        "that talks to the simulator or database to compute EpisodeMetrics."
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
    start_wall = time.time()
    metrics = measurement_backend(setpoints, episode_duration_s, context)
    elapsed = time.time() - start_wall

    reward = compute_reward(metrics, reward_config)

    if metrics.extra is None:
        metrics.extra = {}
    metrics.extra.setdefault("episode_wall_seconds", elapsed)

    return EpisodeResult(setpoints=setpoints, metrics=metrics, reward=reward)
