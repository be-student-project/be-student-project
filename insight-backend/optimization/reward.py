"""
Reward function for optimization episodes.

Computes a scalar reward from episode metrics and setpoints, balancing
throughput against anomaly risk, alarms, scrap, and setpoint changes.
"""

from typing import Dict, Optional

from .models import EpisodeMetrics


def compute_reward(
    metrics: EpisodeMetrics,
    throughput_ref: float = 100.0,
    anomaly_threshold: float = 1.0,
    baseline_setpoints: Optional[Dict[str, float]] = None,
    setpoints: Optional[Dict[str, float]] = None,
    w_thr: float = 1.0,
    w_anom: float = 2.0,
    w_alarm: float = 2.0,
    w_scrap: float = 1.5,
    w_change: float = 0.25,
) -> float:
    """
    Compute a scalar reward from aggregated episode metrics and setpoints.

    The reward is designed to be maximized by the optimizer and balances
    throughput against anomaly risk, alarm occurrence, scrap fraction, and
    deviation from a baseline configuration.

    Parameters
    ----------
    metrics :
        Aggregated episode metrics returned by the episode runner.
    throughput_ref :
        Reference throughput used to normalize the measured throughput to
        approximately the range [0, 1] for typical operating conditions.
    anomaly_threshold :
        Reference anomaly threshold used for normalization, typically the
        same threshold employed by the anomaly detection system.
    baseline_setpoints :
        Optional mapping from variable names to baseline values used to
        compute the setpoint change penalty. When None, uses the penalty
        from metrics.setpoint_change_penalty.
    setpoints :
        Mapping from controlled variable names to the values used in this
        episode. Used only when baseline_setpoints is provided.
    w_thr, w_anom, w_alarm, w_scrap, w_change :
        Scalar weights controlling the trade-off between throughput and the
        various penalty terms.

    Returns
    -------
    float
        Scalar reward, with higher values representing better performance.
    """
    # Normalize throughput
    if throughput_ref <= 0.0:
        throughput_norm = 0.0
    else:
        throughput_norm = metrics.throughput_per_minute / throughput_ref

    # Normalize anomaly penalty
    if anomaly_threshold <= 0.0:
        anom_penalty = metrics.avg_anomaly_score
    else:
        anom_penalty = metrics.avg_anomaly_score / anomaly_threshold
    anom_penalty = max(0.0, min(2.0, anom_penalty))

    alarm_penalty = metrics.alarm_fraction
    scrap_penalty = metrics.scrap_fraction

    # Compute setpoint change penalty
    if baseline_setpoints is not None and setpoints is not None:
        change_penalty = 0.0
        for name, base_value in baseline_setpoints.items():
            if name in setpoints:
                delta = abs(setpoints[name] - base_value)
                change_penalty += delta
    else:
        change_penalty = metrics.setpoint_change_penalty

    reward = (
        w_thr * throughput_norm
        - w_anom * anom_penalty
        - w_alarm * alarm_penalty
        - w_scrap * scrap_penalty
        - w_change * change_penalty
    )
    return reward
