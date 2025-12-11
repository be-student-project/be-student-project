"""
Bayesian Optimization using Gaussian Process surrogate model.

This module provides a proper Bayesian optimization implementation
using scikit-optimize for intelligent hyperparameter search.

The Goal
Find the best machine settings (like ChuckSpeedRPM, belt speeds, etc.) that maximize production throughput while minimizing defects and anomalies.

How It Works - Step by Step
1. Random Exploration (Episodes 1-5)

The system starts by trying 5 completely random combinations of settings
It's like trying different recipes without any plan - just gathering data
Each "episode" runs for 30 seconds and collects: throughput, anomaly scores, and defects
2. Learning Pattern (Episode 6+)

Now the Bayesian optimizer gets smart - it builds a mathematical model of how settings affect results
It predicts: "If I set ChuckSpeedRPM to 120, throughput will probably be X with Y anomalies"
But here's the clever part...
3. Exploration vs. Exploitation Balance

This balances two strategies:

Exploit: Try settings near the best result so far (safe bet)
Explore: Try uncertain areas that might hide better results (risky bet)
4. The Reward Formula

Good throughput = positive points
Anomalies = huge penalty (x100)
Defects = big penalty (x50)
The optimizer tries to maximize this reward number.

5. Continuous Improvement Loop
Every 60 seconds:

Use current best knowledge → suggest new setpoints
Run 30-second test episode with those setpoints
Observe results (throughput, anomalies, defects)
Update the model: "Ah, high speed + tight nip = more defects"
Next suggestion gets smarter
6. Writing Suggestions
After each episode (with 120-second cooldown between suggestions):

Compares new result to historical best
If improvement found → writes suggestion to OPC UA tags
HMI displays: "Try ChuckSpeedRPM=116.7 for better throughput"
"""

from __future__ import annotations

import logging
import pickle
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

try:
    from skopt import Optimizer
    from skopt.space import Real
    from skopt.learning import GaussianProcessRegressor
    from skopt.learning.gaussian_process.kernels import Matern
    SKOPT_AVAILABLE = True
except ImportError:
    SKOPT_AVAILABLE = False
    Optimizer = None
    Real = None

from .models import EpisodeResult, EpisodeMetrics
from . import adaptive_methods

logger = logging.getLogger("insight.optimization.bayesian")


@dataclass
class BayesianOptimizerConfig:
    """Configuration for Bayesian optimization."""
    
    # Acquisition function: "EI" (Expected Improvement), "LCB" (Lower Confidence Bound), "PI" (Probability of Improvement)
    acq_func: str = "EI"
    
    # Exploration-exploitation tradeoff (higher = more exploration)
    # For LCB: kappa parameter
    # For EI/PI: xi parameter
    acq_func_kwargs: Dict[str, float] = field(default_factory=lambda: {"xi": 0.01})
    
    # Number of initial random samples before using GP
    n_initial_points: int = 5
    
    # Whether to use gradients for acquisition optimization
    acq_optimizer: str = "auto"
    
    # Random seed for reproducibility
    random_state: int = 42
    
    # Noise level estimate for observations
    noise: float = 0.1
    
    # Path to save/load optimizer state
    state_path: Optional[str] = None
    
    # Adaptive bounds expansion factor (e.g., 1.2 = 20% wider than observed range)
    bounds_expansion_factor: float = 1.15
    
    # Minimum observations before adapting bounds
    min_obs_for_adaptation: int = 10
    
    # Enable adaptive acquisition function parameters
    adaptive_acq_params: bool = True
    
    # Enable adaptive reward weight tuning
    adaptive_reward_weights: bool = True


class BayesianOptimizer:
    """
    Bayesian Optimizer using Gaussian Process surrogate model.
    
    This optimizer learns a probabilistic model of the objective function
    and uses an acquisition function to intelligently select the next
    parameters to evaluate.
    
    Example:
        >>> bounds = {"speed": (80, 120), "tension": (30, 60)}
        >>> optimizer = BayesianOptimizer(bounds)
        >>> 
        >>> # Get next point to evaluate
        >>> params = optimizer.ask()
        >>> 
        >>> # Evaluate and report result
        >>> reward = run_episode(params)
        >>> optimizer.tell(params, reward)
        >>> 
        >>> # Get best found so far
        >>> best_params, best_reward = optimizer.get_best()
    """
    
    def __init__(
        self,
        parameter_bounds: Dict[str, Tuple[float, float]],
        config: Optional[BayesianOptimizerConfig] = None,
    ):
        """
        Initialize the Bayesian optimizer.
        
        Args:
            parameter_bounds: Dict mapping parameter names to (min, max) bounds
            config: Optional configuration object
        """
        if not SKOPT_AVAILABLE:
            raise ImportError(
                "scikit-optimize is required for Bayesian optimization. "
                "Install it with: pip install scikit-optimize"
            )
        
        self.config = config or BayesianOptimizerConfig()
        self.parameter_bounds = parameter_bounds
        self.parameter_names = list(parameter_bounds.keys())
        
        # Build search space (Real is guaranteed to be available after SKOPT_AVAILABLE check)
        self._space = [
            Real(low, high, name=name)  # type: ignore[misc]
            for name, (low, high) in parameter_bounds.items()
        ]
        
        # Initialize optimizer with Gaussian Process
        self._optimizer = Optimizer(  # type: ignore[misc]
            dimensions=self._space,
            base_estimator=self._create_gp(),
            acq_func=self.config.acq_func,
            acq_func_kwargs=self.config.acq_func_kwargs,
            n_initial_points=self.config.n_initial_points,
            acq_optimizer=self.config.acq_optimizer,
            random_state=self.config.random_state,
        )
        
        # Track history
        self._observations: List[Tuple[Dict[str, float], float]] = []
        self._episode_history: List[EpisodeResult] = []
        self._best_params: Optional[Dict[str, float]] = None
        self._best_reward: float = float("-inf")
        
        # Adaptive bounds tracking
        self._initial_bounds = dict(parameter_bounds)
        self._adaptive_bounds = dict(parameter_bounds)
        
        # Adaptive reward weights (default balanced configuration)
        self._reward_weights = {
            "throughput": 1.0,
            "anomaly": 2.0,
            "alarm": 2.0,
            "scrap": 1.5,
            "change": 0.25,
        }
        
        logger.info(
            "Initialized adaptive Bayesian optimizer with %d parameters: %s",
            len(self.parameter_names),
            self.parameter_names,
        )
        logger.info("Initial bounds: %s", self._initial_bounds)
        logger.info("Adaptive features enabled: bounds=%s, acq_params=%s, reward_weights=%s",
                   True, self.config.adaptive_acq_params, self.config.adaptive_reward_weights)
    
    def _create_gp(self) -> Any:
        """Create a Gaussian Process regressor with Matern kernel."""
        kernel = Matern(  # type: ignore[misc]
            length_scale=1.0,
            length_scale_bounds=(1e-3, 1e3),
            nu=2.5,  # Smoothness parameter
        )
        return GaussianProcessRegressor(  # type: ignore[misc]
            kernel=kernel,
            alpha=self.config.noise ** 2,  # Noise variance
            normalize_y=True,
            n_restarts_optimizer=2,
            random_state=self.config.random_state,
        )
    
    def ask(self) -> Dict[str, float]:
        """
        Get the next parameter configuration to evaluate.
        
        Returns:
            Dict mapping parameter names to suggested values
        """
        # Get next point from optimizer (list of values)
        point: List[float] = self._optimizer.ask()  # type: ignore[assignment]
        
        # Convert to named dict
        params = {
            name: round(value, 2)
            for name, value in zip(self.parameter_names, point)
        }
        
        logger.debug("Bayesian optimizer suggests: %s", params)
        return params
    
    def tell(self, params: Dict[str, float], reward: float) -> None:
        """
        Report the result of evaluating a parameter configuration.
        
        Args:
            params: The parameter configuration that was evaluated
            reward: The reward/objective value (higher is better)
        """
        # Convert to list in correct order
        point = [params[name] for name in self.parameter_names]
        
        # skopt minimizes, so negate reward
        self._optimizer.tell(point, -reward)
        
        # Track observation
        self._observations.append((dict(params), reward))
        
        # Update best
        if reward > self._best_reward:
            self._best_reward = reward
            self._best_params = dict(params)
            logger.info(
                "New best configuration found! Reward: %.4f, Params: %s",
                reward,
                params,
            )
        
        logger.debug(
            "Recorded observation %d: reward=%.4f",
            len(self._observations),
            reward,
        )
    
    def tell_episode(self, result: EpisodeResult) -> None:
        """
        Report an EpisodeResult from the optimization backend.
        Triggers adaptive learning mechanisms.
        
        Args:
            result: The episode result containing setpoints and reward
        """
        # Store full episode for adaptive learning
        self._episode_history.append(result)
        
        # Filter setpoints to only include optimizable parameters
        params = {
            k: v for k, v in result.setpoints.items()
            if k in self.parameter_names
        }
        self.tell(params, result.reward)
        
        # Trigger adaptive mechanisms after sufficient observations
        if len(self._episode_history) >= self.config.min_obs_for_adaptation:
            # Adapt bounds
            self._adaptive_bounds = adaptive_methods.adapt_bounds(
                self._observations,
                self.parameter_names,
                self._initial_bounds,
                self.config.bounds_expansion_factor,
            )
            
            # Adapt acquisition parameters
            if self.config.adaptive_acq_params:
                self.config.acq_func_kwargs = adaptive_methods.adapt_acquisition_params(
                    self._observations,
                    self._best_reward,
                    self.config.acq_func,
                    self.config.acq_func_kwargs,
                )
            
            # Adapt reward weights
            if self.config.adaptive_reward_weights:
                self._reward_weights = adaptive_methods.adapt_reward_weights(
                    self._episode_history,
                    self._reward_weights,
                )
    
    def get_best(self) -> Tuple[Optional[Dict[str, float]], float]:
        """
        Get the best parameter configuration found so far.
        
        Returns:
            Tuple of (best_params, best_reward)
        """
        return self._best_params, self._best_reward
    
    def get_expected_improvement(self, params: Dict[str, float]) -> float:
        """
        Calculate the expected improvement at a given point.
        
        Args:
            params: Parameter configuration to evaluate
            
        Returns:
            Expected improvement value
        """
        if len(self._observations) < self.config.n_initial_points:
            return float("nan")
        
        point = [[params[name] for name in self.parameter_names]]
        
        # Get GP predictions
        try:
            models = self._optimizer.models
            if models:
                gp = models[-1]
                mu, sigma = gp.predict(point, return_std=True)
                
                # Calculate EI
                best_y = -self._best_reward  # skopt minimizes
                improvement = best_y - mu[0]
                
                if sigma[0] > 0:
                    from scipy.stats import norm
                    z = improvement / sigma[0]
                    ei = improvement * norm.cdf(z) + sigma[0] * norm.pdf(z)
                    return float(ei)
        except Exception as e:
            logger.debug("Could not calculate EI: %s", e)
        
        return 0.0
    
    def get_prediction(self, params: Dict[str, float]) -> Tuple[float, float]:
        """
        Get the GP prediction (mean and std) for a parameter configuration.
        
        Args:
            params: Parameter configuration
            
        Returns:
            Tuple of (predicted_mean, predicted_std)
        """
        if len(self._observations) < self.config.n_initial_points:
            return 0.0, float("inf")
        
        point = [[params[name] for name in self.parameter_names]]
        
        try:
            models = self._optimizer.models
            if models:
                gp = models[-1]
                mu, sigma = gp.predict(point, return_std=True)
                # Negate because skopt minimizes
                return float(-mu[0]), float(sigma[0])
        except Exception as e:
            logger.debug("Could not get prediction: %s", e)
        
        return 0.0, float("inf")
    
    @property
    def n_observations(self) -> int:
        """Number of observations recorded."""
        return len(self._observations)
    
    @property
    def observations(self) -> List[Tuple[Dict[str, float], float]]:
        """List of all (params, reward) observations."""
        return list(self._observations)
    
    @property
    def adaptive_bounds(self) -> Dict[str, Tuple[float, float]]:
        """Current adaptive bounds learned from observations."""
        return dict(self._adaptive_bounds)
    
    @property
    def reward_weights(self) -> Dict[str, float]:
        """Current adaptive reward weights."""
        return dict(self._reward_weights)
    
    def get_learned_baseline(self) -> Optional[Dict[str, float]]:
        """
        Get the learned baseline configuration from historical best results.
        
        Returns:
            Best setpoints found, or None if no observations yet
        """
        return dict(self._best_params) if self._best_params else None
    
    def get_safe_operating_range(self) -> Dict[str, Dict[str, float]]:
        """
        Get the observed safe operating range for each parameter.
        
        Returns:
            Dict mapping param names to statistics
        """
        return adaptive_methods.get_safe_operating_range(
            self._observations,
            self.parameter_names,
            self._adaptive_bounds,
        )
    
    def get_metric_statistics(self) -> Dict[str, Any]:
        """
        Get statistics about observed metrics across all episodes.
        
        Returns:
            Dict with aggregated metric statistics
        """
        return adaptive_methods.get_metric_statistics(self._episode_history)
    
    def save_state(self, path: Optional[str] = None) -> None:
        """
        Save optimizer state to disk including adaptive learning state.
        
        Args:
            path: File path (uses config.state_path if not provided)
        """
        save_path = path or self.config.state_path
        if not save_path:
            logger.warning("No save path specified, skipping state save")
            return
        
        state = {
            "optimizer": self._optimizer,
            "observations": self._observations,
            "episode_history": self._episode_history,
            "best_params": self._best_params,
            "best_reward": self._best_reward,
            "parameter_bounds": self.parameter_bounds,
            "initial_bounds": self._initial_bounds,
            "adaptive_bounds": self._adaptive_bounds,
            "reward_weights": self._reward_weights,
            "config": self.config,
        }
        
        Path(save_path).parent.mkdir(parents=True, exist_ok=True)
        with open(save_path, "wb") as f:
            pickle.dump(state, f)
        
        logger.info("Saved adaptive optimizer state to %s", save_path)
        logger.debug("Saved state includes %d episodes, adaptive bounds: %s",
                    len(self._episode_history), self._adaptive_bounds)
    
    def load_state(self, path: Optional[str] = None) -> bool:
        """
        Load optimizer state from disk including adaptive learning state.
        
        Args:
            path: File path (uses config.state_path if not provided)
            
        Returns:
            True if state was loaded successfully
        """
        load_path = path or self.config.state_path
        if not load_path or not Path(load_path).exists():
            return False
        
        try:
            with open(load_path, "rb") as f:
                state = pickle.load(f)
            
            self._optimizer = state["optimizer"]
            self._observations = state["observations"]
            self._episode_history = state.get("episode_history", [])
            self._best_params = state["best_params"]
            self._best_reward = state["best_reward"]
            
            # Load adaptive state if available
            if "adaptive_bounds" in state:
                self._adaptive_bounds = state["adaptive_bounds"]
            if "reward_weights" in state:
                self._reward_weights = state["reward_weights"]
            if "initial_bounds" in state:
                self._initial_bounds = state["initial_bounds"]
            
            logger.info(
                "Loaded adaptive optimizer state from %s (%d observations, %d episodes, best=%.4f)",
                load_path,
                len(self._observations),
                len(self._episode_history),
                self._best_reward,
            )
            logger.info("Loaded adaptive bounds: %s", self._adaptive_bounds)
            logger.info("Loaded reward weights: %s", self._reward_weights)
            return True
        except Exception as e:
            logger.warning("Failed to load optimizer state: %s", e)
            return False
    
    def get_convergence_info(self) -> Dict[str, Any]:
        """
        Get comprehensive information about optimization convergence and learning.
        
        Returns:
            Dict with convergence metrics and adaptive learning status
        """
        if not self._observations:
            return {
                "n_observations": 0,
                "n_episodes": 0,
                "best_reward": None,
                "converged": False,
                "adaptive_status": "insufficient_data",
            }
        
        rewards = [r for _, r in self._observations]
        
        # Check if rewards have stabilized (last 5 within 1% of best)
        converged = False
        if len(rewards) >= 10:
            recent = rewards[-5:]
            if self._best_reward > 0:
                threshold = self._best_reward * 0.01
                converged = all(
                    abs(r - self._best_reward) < threshold
                    for r in recent
                )
        
        # Determine adaptive status
        adaptive_status = "learning"
        if len(self._observations) < self.config.min_obs_for_adaptation:
            adaptive_status = "initializing"
        elif converged:
            adaptive_status = "converged"
        elif len(rewards) >= 50:
            # Check if stuck
            recent_10 = rewards[-10:]
            if np.std(recent_10) < 0.05 * abs(np.mean(recent_10)):
                adaptive_status = "exploring_plateau"
        
        info = {
            "n_observations": len(self._observations),
            "n_episodes": len(self._episode_history),
            "best_reward": self._best_reward,
            "best_params": self._best_params,
            "mean_reward": float(np.mean(rewards)),
            "std_reward": float(np.std(rewards)),
            "reward_trend": rewards[-10:] if len(rewards) >= 10 else rewards,
            "converged": converged,
            "adaptive_status": adaptive_status,
            "adaptive_bounds": self._adaptive_bounds,
            "reward_weights": self._reward_weights,
            "acq_params": self.config.acq_func_kwargs,
        }
        
        # Add learned insights
        if len(self._observations) >= self.config.min_obs_for_adaptation:
            info["safe_operating_ranges"] = self.get_safe_operating_range()
            info["metric_statistics"] = self.get_metric_statistics()
        
        return info


def create_optimizer(
    parameter_bounds: Dict[str, Tuple[float, float]],
    acq_func: str = "EI",
    n_initial_points: int = 5,
    state_path: Optional[str] = None,
    adaptive_bounds: bool = True,
    adaptive_acq_params: bool = True,
    adaptive_reward_weights: bool = True,
    bounds_expansion_factor: float = 1.15,
) -> BayesianOptimizer:
    """
    Factory function to create an adaptive Bayesian optimizer.
    
    Args:
        parameter_bounds: Dict mapping parameter names to (min, max) bounds.
                         These serve as safety limits.
        acq_func: Acquisition function ("EI", "LCB", "PI")
        n_initial_points: Number of random samples before using GP
        state_path: Optional path to save/load state
        adaptive_bounds: Enable adaptive bounds learning
        adaptive_acq_params: Enable adaptive acquisition parameter tuning
        adaptive_reward_weights: Enable adaptive reward weight tuning
        bounds_expansion_factor: How much to expand around successful regions (1.15 = 15%)
        
    Returns:
        Configured adaptive BayesianOptimizer instance
    """
    config = BayesianOptimizerConfig(
        acq_func=acq_func,
        n_initial_points=n_initial_points,
        state_path=state_path,
        bounds_expansion_factor=bounds_expansion_factor,
        adaptive_acq_params=adaptive_acq_params,
        adaptive_reward_weights=adaptive_reward_weights,
    )
    
    optimizer = BayesianOptimizer(parameter_bounds, config)
    
    # Try to load existing state (includes learned adaptations)
    if state_path:
        loaded = optimizer.load_state()
        if loaded:
            logger.info("Resumed optimization with learned adaptations")
        else:
            logger.info("Starting new adaptive optimization")
    
    return optimizer


# Export infer_bounds function for convenience
infer_bounds_from_safety_limits = adaptive_methods.infer_bounds_from_safety_limits
