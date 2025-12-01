"""
Optimization package for simulation-based setpoint tuning.

This package provides episode data models, a reward function, and simple
optimizers that can evaluate different machine setpoints against the
current simulation and anomaly detection pipeline.
"""

from .models import EpisodeMetrics, EpisodeResult
from .runner import run_episode, RewardConfig
from .random_search import RandomSearchOptimizer

__all__ = [
    "EpisodeMetrics",
    "EpisodeResult",
    "RewardConfig",
    "run_episode",
    "RandomSearchOptimizer",
]
