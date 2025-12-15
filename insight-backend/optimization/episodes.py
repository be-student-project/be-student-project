from dataclasses import dataclass
from typing import Dict, Any, List


@dataclass
class EpisodeMetrics:
    """
    Aggregated performance metrics for a single optimization episode.

    All metrics are computed over the active episode window and are intended
    to be comparable across different setpoint configurations.

    Attributes
    ----------
    throughput_per_minute:
        Average production throughput expressed as units per minute, typically
        derived from BagCount increments over the episode duration.
    avg_anomaly_score:
        Average anomaly score over all timesteps during the episode.
    max_anomaly_score:
        Maximum anomaly score during the episode window.
    alarm_fraction:
        Fraction of episode time where alarms were active, in the range [0, 1].
    scrap_fraction:
        Fraction of produced units that should be treated as scrap or low
        quality, if such a proxy is available from the simulator. When no
        direct scrap measure exists, this can be derived from thresholds on
        anomaly score, alarms, or quality tags.
    setpoint_change_penalty:
        Dimensionless penalty summarizing the distance of current setpoints
        from a chosen baseline configuration, typically normalized to be of
        similar magnitude as other metrics.
    extra:
        Optional dictionary with additional episode metrics that may be useful
        for diagnostics or later analysis but are not directly used in the
        reward function.
    """
    throughput_per_minute: float
    avg_anomaly_score: float
    max_anomaly_score: float
    alarm_fraction: float
    scrap_fraction: float
    setpoint_change_penalty: float
    extra: Dict[str, Any]


@dataclass
class EpisodeResult:
    """
    Result of running one closed-loop optimization episode.

    Attributes
    ----------
    episode_id:
        Opaque identifier linking this episode to an optimization run, which
        can be used for logging and reproducibility.
    setpoints:
        Dictionary mapping controlled variable names to the numeric setpoint
        values applied during the episode.
    metrics:
        Aggregated performance metrics computed from the episode data.
    reward:
        Scalar reward value computed from metrics and setpoints. This value is
        maximized by the optimizer; a higher reward represents better overall
        performance according to the chosen trade-offs.
    raw_trace:
        Optional list of low-level samples captured during the episode,
        typically a time-ordered sequence of dictionaries. This can be used
        for debugging, offline plotting, or feeding a separate analysis
        pipeline. For production use this may be omitted or stored externally
        to keep memory usage bounded.
    """
    episode_id: str
    setpoints: Dict[str, float]
    metrics: EpisodeMetrics
    reward: float
    raw_trace: List[Dict[str, Any]]
