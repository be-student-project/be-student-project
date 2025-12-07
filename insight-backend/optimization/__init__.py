"""
Optimization package for simulation-based setpoint tuning.

This package provides episode data models, a reward function, and 
optimizers (including Bayesian optimization) that can evaluate different 
machine setpoints against the current simulation and anomaly detection pipeline.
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

# Bayesian optimization (optional, requires scikit-optimize)
try:
    from .bayesian import (
        BayesianOptimizer,
        BayesianOptimizerConfig,
        create_optimizer as create_bayesian_optimizer,
        SKOPT_AVAILABLE,
    )
except ImportError:
    BayesianOptimizer = None  # type: ignore
    BayesianOptimizerConfig = None  # type: ignore
    create_bayesian_optimizer = None  # type: ignore
    SKOPT_AVAILABLE = False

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
    # Bayesian optimization
    "BayesianOptimizer",
    "BayesianOptimizerConfig",
    "create_bayesian_optimizer",
    "SKOPT_AVAILABLE",
]
