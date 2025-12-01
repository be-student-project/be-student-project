"""
Data models for optimization episodes and results.

These models describe the metrics collected during an optimization
episode and the aggregated result used for ranking different
setpoint configurations.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Any


@dataclass
class EpisodeMetrics:
    """
    Metrics collected during a single optimization episode.

    Attributes
    ----------
    throughput :
        Total or average throughput achieved during the episode, for example
        output units per minute or meters of web per minute.
    energy_per_unit :
        Energy consumed per produced unit. Can be derived from power and
        throughput data when available.
    scrap_rate :
        Fraction of production classified as scrap or defects in the
        interval [0.0, 1.0]. If only counts are available, this can be
        computed as scrap_items / total_items.
    anomaly_score_mean :
        Average anomaly score over the episode as produced by the anomaly
        detector. Higher values indicate more abnormal behavior.
    anomaly_violation_fraction :
        Fraction of time the anomaly score exceeded a configured anomaly
        threshold. Used as a measure of stability or risk.
    extra :
        Optional dictionary for additional episode-specific metrics that
        may be useful for later analysis or explanation.
    """

    throughput: float
    energy_per_unit: float
    scrap_rate: float
    anomaly_score_mean: float
    anomaly_violation_fraction: float
    extra: Dict[str, Any]


@dataclass
class EpisodeResult:
    """
    Aggregated result for an optimization episode.

    Attributes
    ----------
    setpoints :
        Dictionary of control variables used for the episode, for example
        target_speed or tension_setpoint values that were applied.
    metrics :
        Collected EpisodeMetrics instance describing the behavior of the
        machine during the episode under the chosen setpoints.
    reward :
        Scalar reward value computed from the metrics. Higher reward
        values represent better overall performance according to the
        configured optimization objective.
    """

    setpoints: Dict[str, float]
    metrics: EpisodeMetrics
    reward: float
