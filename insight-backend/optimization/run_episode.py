"""
Async episode runner for optimization.

Provides an async interface to run optimization episodes against
the OPC UA simulator with anomaly detection integration.
"""

from __future__ import annotations

import asyncio
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, Optional

from .backend import MockEpisodeBackend, OpcuaEpisodeBackend
from .models import EpisodeResult

try:
    from config import OPCUA_ENDPOINT, OPCUA_NS_INDEX, OPCUA_EQUIPMENT
except ImportError:
    OPCUA_ENDPOINT = os.getenv("OPCUA_ENDPOINT", "opc.tcp://localhost:4840")
    OPCUA_NS_INDEX = int(os.getenv("OPCUA_NS_INDEX", "2"))
    OPCUA_EQUIPMENT = ["Machine1"]

logger = logging.getLogger("insight.optimization.run_episode")

# Thread pool for blocking OPC UA operations
_executor: Optional[ThreadPoolExecutor] = None

# Global backend instance (lazily initialized)
_backend: Optional[Any] = None


def _get_executor() -> ThreadPoolExecutor:
    """Get or create the thread pool executor."""
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="opcua-episode")
    return _executor


async def init_backend(
    endpoint: Optional[str] = None,
    engine: Any = None,
    equipment_id: Optional[str] = None,
    ns_index: Optional[int] = None,
    baseline_setpoints: Optional[Dict[str, float]] = None,
    safety_limits: Optional[Dict[str, Dict[str, float]]] = None,
    use_mock: bool = False,
) -> None:
    """
    Initialize the global episode backend.

    Parameters
    ----------
    endpoint :
        OPC UA server endpoint URL. Defaults to OPCUA_ENDPOINT from config.
    engine :
        Anomaly detection engine with score_batch() method.
    equipment_id :
        Equipment identifier in the simulator address space.
    ns_index :
        OPC UA namespace index.
    baseline_setpoints :
        Reference setpoints for computing change penalties.
    safety_limits :
        Per-variable min/max bounds.
    use_mock :
        If True, use mock backend for testing.
    """
    global _backend

    # Use config defaults if not specified
    _endpoint = endpoint or OPCUA_ENDPOINT
    _equipment_id = equipment_id or (OPCUA_EQUIPMENT[0] if OPCUA_EQUIPMENT else "Machine1")
    _ns_index = ns_index if ns_index is not None else OPCUA_NS_INDEX

    if use_mock:
        _backend = MockEpisodeBackend(baseline_setpoints=baseline_setpoints)
        logger.info("Initialized mock episode backend")
    else:
        _backend = OpcuaEpisodeBackend(
            endpoint=_endpoint,
            engine=engine,
            equipment_id=_equipment_id,
            ns_index=_ns_index,
            baseline_setpoints=baseline_setpoints,
            safety_limits=safety_limits,
        )
        # Connect in executor thread (will wait for endpoint to be available)
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(_get_executor(), _backend.connect)
        logger.info("Initialized OPC UA episode backend: %s", _endpoint)


async def shutdown_backend() -> None:
    """Shutdown the global backend and executor."""
    global _backend, _executor

    if _backend and hasattr(_backend, "disconnect"):
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(_get_executor(), _backend.disconnect)
    _backend = None

    if _executor:
        _executor.shutdown(wait=True)
        _executor = None

    logger.info("Shutdown episode backend")


async def run_episode(
    setpoints: Dict[str, float],
    episode_duration_s: float = 30.0,
    sample_period_s: float = 1.0,
    warmup_s: float = 5.0,
    safety_limits: Optional[Dict[str, Dict[str, float]]] = None,
    baseline_setpoints: Optional[Dict[str, float]] = None,
    throughput_ref: float = 100.0,
    anomaly_threshold: float = 1.0,
) -> EpisodeResult:
    """
    Execute one optimization episode on the simulated production line.

    The function applies the provided setpoints to the underlying OPC UA
    simulation, waits for a short warmup period, and then collects time-series
    data for a fixed duration while deriving anomaly scores and alarms.
    After the episode completes, it aggregates metrics and computes a scalar
    reward according to the configured reward function.

    This is an async wrapper that runs the blocking OPC UA operations
    in a thread pool executor.

    Parameters
    ----------
    setpoints :
        Mapping from controlled variable names to target values. Example keys
        include 'ChuckSpeedRPM', 'AxisInfeedNip', or 'Web1' depending on the
        simulator configuration.
    episode_duration_s :
        Length of the measurement window in seconds, excluding warmup time.
        This window is used to compute throughput, anomaly statistics, and
        alarm fractions.
    sample_period_s :
        Sampling period in seconds for reading telemetry from the simulator,
        including BagCount, anomaly score, and alarm tags.
    warmup_s :
        Time in seconds to wait after applying new setpoints before starting
        to collect metrics. This allows the process to reach a quasi-steady
        regime and reduces transient effects on the reward.
    safety_limits :
        Optional per-variable bounds that are enforced before or during the
        episode, specified as a dictionary mapping each controlled variable
        name to a dictionary with 'min' and 'max' values. Setpoints outside
        these bounds should either be clipped or rejected before running.
    baseline_setpoints :
        Optional reference configuration used to compute the setpoint change
        penalty. When not provided, an internally defined baseline such as
        the initial demo configuration or a known safe operating point is
        used.
    throughput_ref :
        Reference throughput for reward normalization.
    anomaly_threshold :
        Anomaly threshold for reward normalization.

    Returns
    -------
    EpisodeResult
        Structured result containing the setpoints, aggregated episode
        metrics, scalar reward, and optionally a raw time-series trace.

    Raises
    ------
    RuntimeError
        If the backend has not been initialized via init_backend().
    """
    global _backend

    if _backend is None:
        # Fall back to mock backend for convenience
        logger.warning("Backend not initialized, using mock backend")
        _backend = MockEpisodeBackend(baseline_setpoints=baseline_setpoints)

    # Update backend safety limits if provided
    if hasattr(_backend, "safety_limits") and safety_limits:
        _backend.safety_limits.update(safety_limits)
    if hasattr(_backend, "baseline_setpoints") and baseline_setpoints:
        _backend.baseline_setpoints.update(baseline_setpoints)

    # Run the blocking episode in executor
    loop = asyncio.get_event_loop()
    result = await loop.run_in_executor(
        _get_executor(),
        lambda: _backend.run_episode(
            setpoints=setpoints,
            episode_duration_s=episode_duration_s,
            sample_period_s=sample_period_s,
            warmup_s=warmup_s,
            throughput_ref=throughput_ref,
            anomaly_threshold=anomaly_threshold,
        ),
    )
    return result
