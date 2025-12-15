"""
Data models for optimization episodes and results.

These models describe the metrics collected during an optimization
episode and the aggregated result used for ranking different
setpoint configurations.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Any, List, Optional


@dataclass
class EpisodeMetrics:
    """
    Aggregated performance metrics for a single optimization episode.

    All metrics are computed over the active episode window and are intended
    to be comparable across different setpoint configurations.

    Attributes
    ----------
    throughput_per_minute :
        Average production throughput expressed as units per minute, typically
        derived from BagCount increments over the episode duration.
    avg_anomaly_score :
        Average anomaly score over all timesteps during the episode.
    max_anomaly_score :
        Maximum anomaly score during the episode window.
    alarm_fraction :
        Fraction of episode time where alarms were active, in the range [0, 1].
    scrap_fraction :
        Fraction of produced units that should be treated as scrap or low
        quality. When no direct scrap measure exists, this can be derived from
        thresholds on anomaly score, alarms, or quality tags.
    setpoint_change_penalty :
        Dimensionless penalty summarizing the distance of current setpoints
        from a chosen baseline configuration.
    extra :
        Optional dictionary with additional episode metrics for diagnostics.
    """

    throughput_per_minute: float
    avg_anomaly_score: float
    max_anomaly_score: float
    alarm_fraction: float
    scrap_fraction: float
    setpoint_change_penalty: float = 0.0
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class EpisodeResult:
    """
    Result of running one closed-loop optimization episode.

    Attributes
    ----------
    episode_id :
        Opaque identifier linking this episode to an optimization run.
    setpoints :
        Dictionary mapping controlled variable names to the numeric setpoint
        values applied during the episode.
    metrics :
        Aggregated performance metrics computed from the episode data.
    reward :
        Scalar reward value computed from metrics and setpoints. Higher values
        represent better overall performance.
    raw_trace :
        Optional list of low-level samples captured during the episode for
        debugging or offline analysis.
    """

    episode_id: str
    setpoints: Dict[str, float]
    metrics: EpisodeMetrics
    reward: float
    raw_trace: Optional[List[Dict[str, Any]]] = None
