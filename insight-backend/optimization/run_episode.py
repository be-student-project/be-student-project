import uuid
from typing import Dict, Optional


async def run_episode(
    setpoints: Dict[str, float],
    episode_duration_s: float = 30.0,
    sample_period_s: float = 1.0,
    warmup_s: float = 5.0,
    safety_limits: Optional[Dict[str, Dict[str, float]]] = None,
    baseline_setpoints: Optional[Dict[str, float]] = None,
) -> EpisodeResult:
    """
    Execute one optimization episode on the simulated production line.

    The function applies the provided setpoints to the underlying OPC UA
    simulation, waits for a short warmup period, and then collects time-series
    data for a fixed duration while deriving anomaly scores and alarms.
    After the episode completes, it aggregates metrics and computes a scalar
    reward according to the configured reward function.

    Parameters
    ----------
    setpoints:
        Mapping from controlled variable names to target values. Example keys
        include 'ChuckSpeedRPM', 'AxisInfeedNip', or 'Web1' depending on the
        simulator configuration.
    episode_duration_s:
        Length of the measurement window in seconds, excluding warmup time.
        This window is used to compute throughput, anomaly statistics, and
        alarm fractions.
    sample_period_s:
        Sampling period in seconds for reading telemetry from the simulator,
        including BagCount, anomaly score, and alarm tags.
    warmup_s:
        Time in seconds to wait after applying new setpoints before starting
        to collect metrics. This allows the process to reach a quasi-steady
        regime and reduces transient effects on the reward.
    safety_limits:
        Optional per-variable bounds that are enforced before or during the
        episode, specified as a dictionary mapping each controlled variable
        name to a dictionary with 'min' and 'max' values. Setpoints outside
        these bounds should either be clipped or rejected before running.
    baseline_setpoints:
        Optional reference configuration used to compute the setpoint change
        penalty. When not provided, an internally defined baseline such as
        the initial demo configuration or a known safe operating point is
        used.

    Returns
    -------
    EpisodeResult
        Structured result containing the setpoints, aggregated episode
        metrics, scalar reward, and optionally a raw time-series trace.
    """
    raise NotImplementedError
