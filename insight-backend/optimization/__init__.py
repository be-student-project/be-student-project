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
        infer_bounds_from_safety_limits,
        SKOPT_AVAILABLE,
    )
    from .adaptive_methods import (
        adapt_bounds,
        adapt_acquisition_params,
        adapt_reward_weights,
        get_safe_operating_range,
        get_metric_statistics,
    )
    from .adaptive_suggestions import (
        compute_adaptive_thresholds,
        compute_optimal_return_factor,
        infer_severity_from_metrics,
        get_confidence_from_history,
    )
except ImportError:
    BayesianOptimizer = None  # type: ignore
    BayesianOptimizerConfig = None  # type: ignore
    create_bayesian_optimizer = None  # type: ignore
    infer_bounds_from_safety_limits = None  # type: ignore
    SKOPT_AVAILABLE = False
    # Adaptive methods stubs
    adapt_bounds = None  # type: ignore
    adapt_acquisition_params = None  # type: ignore
    adapt_reward_weights = None  # type: ignore
    get_safe_operating_range = None  # type: ignore
    get_metric_statistics = None  # type: ignore
    # Adaptive suggestions stubs
    compute_adaptive_thresholds = None  # type: ignore
    compute_optimal_return_factor = None  # type: ignore
    infer_severity_from_metrics = None  # type: ignore
    get_confidence_from_history = None  # type: ignore
    get_safe_operating_range = None  # type: ignore
    get_metric_statistics = None  # type: ignore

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
    "infer_bounds_from_safety_limits",
    "SKOPT_AVAILABLE",
    # Adaptive methods
    "adapt_bounds",
    "adapt_acquisition_params",
    "adapt_reward_weights",
    "get_safe_operating_range",
    "get_metric_statistics",
    # Adaptive suggestions
    "compute_adaptive_thresholds",
    "compute_optimal_return_factor",
    "infer_severity_from_metrics",
    "get_confidence_from_history",
]
