from typing import Dict, Optional


def compute_reward(
    metrics: EpisodeMetrics,
    baseline_setpoints: Optional[Dict[str, float]],
    setpoints: Dict[str, float],
    throughput_ref: float,
    anomaly_threshold: float,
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
    metrics:
        Aggregated episode metrics returned by the episode runner.
    baseline_setpoints:
        Optional mapping from variable names to baseline values used to
        compute the setpoint change penalty. When None, the penalty from
        metrics is used as-is and is assumed to have been computed upstream.
    setpoints:
        Mapping from controlled variable names to the values used in this
        episode. This is used only when baseline_setpoints is provided and
        the penalty must be recomputed inside this function.
    throughput_ref:
        Reference throughput used to normalize the measured throughput to
        approximately the range [0, 1] for typical operating conditions.
    anomaly_threshold:
        Reference anomaly threshold used for normalization, typically the
        same threshold employed by the anomaly detection system for flagging
        events.
    w_thr, w_anom, w_alarm, w_scrap, w_change:
        Scalar weights controlling the trade-off between throughput and the
        various penalty terms.

    Returns
    -------
    float
        Scalar reward, with higher values representing better performance.
    """
    if throughput_ref <= 0.0:
        throughput_norm = 0.0
    else:
        throughput_norm = metrics.throughput_per_minute / throughput_ref

    if anomaly_threshold <= 0.0:
        anom_penalty = metrics.avg_anomaly_score
    else:
        anom_penalty = metrics.avg_anomaly_score / anomaly_threshold
    if anom_penalty < 0.0:
        anom_penalty = 0.0
    if anom_penalty > 2.0:
        anom_penalty = 2.0

    alarm_penalty = metrics.alarm_fraction
    scrap_penalty = metrics.scrap_fraction

    if baseline_setpoints is None:
        change_penalty = metrics.setpoint_change_penalty
    else:
        change_penalty = 0.0
        for name, base_value in baseline_setpoints.items():
            if name not in setpoints:
                continue
            current_value = setpoints[name]
            delta = abs(current_value - base_value)
            change_penalty += delta

    reward = (
        w_thr * throughput_norm
        - w_anom * anom_penalty
        - w_alarm * alarm_penalty
        - w_scrap * scrap_penalty
        - w_change * change_penalty
    )
    return reward
