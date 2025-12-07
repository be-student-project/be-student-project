"""
Optimization package for simulation-based setpoint tuning.

This package provides episode data models, a reward function, and simple
optimizers that can evaluate different machine setpoints against the
current simulation and anomaly detection pipeline.
"""

from .models import EpisodeMetrics, EpisodeResult
from .runner import run_episode as run_episode_sync, RewardConfig
from .run_episode import run_episode, init_backend, shutdown_backend
from .backend import OpcuaEpisodeBackend, MockEpisodeBackend
from .reward import compute_reward
from .random_search import RandomSearchOptimizer
from .suggestions import (
    SetpointSuggestion,
    OptimizationSuggestions,
    generate_suggestions_local,
    generate_suggestions_llm,
    format_suggestions_for_hmi,
    TAG_REGISTRY,
)
from .runner_loop import OptimizationRunner

__all__ = [
    # Data models
    "EpisodeMetrics",
    "EpisodeResult",
    # Reward
    "RewardConfig",
    "compute_reward",
    # Sync runner (legacy)
    "run_episode_sync",
    # Async runner (preferred)
    "run_episode",
    "init_backend",
    "shutdown_backend",
    # Backends
    "OpcuaEpisodeBackend",
    "MockEpisodeBackend",
    # Optimizers
    "RandomSearchOptimizer",
    # Continuous runner (like Advisor)
    "OptimizationRunner",
    # Suggestions (Advisor-compatible)
    "SetpointSuggestion",
    "OptimizationSuggestions",
    "generate_suggestions_local",
    "generate_suggestions_llm",
    "format_suggestions_for_hmi",
    "TAG_REGISTRY",
]
