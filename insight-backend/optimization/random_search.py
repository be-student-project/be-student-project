"""
Simple random-search optimizer for machine setpoints.

This module provides a synchronous random-search optimizer that samples
setpoints within configured bounds, evaluates each candidate via the
episode runner, and tracks the best observed configuration and score.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Dict, Tuple, List, Callable, Optional, Any

from .models import EpisodeResult
from .runner import run_episode, RewardConfig


@dataclass
class SetpointBounds:
    """
    Bounds for a single continuous setpoint variable.

    Attributes
    ----------
    minimum :
        Lower bound for the variable.
    maximum :
        Upper bound for the variable.
    """

    minimum: float
    maximum: float


@dataclass
class OptimizationConfig:
    """
    Configuration for a random-search optimization run.

    Attributes
    ----------
    setpoint_bounds :
        Mapping from setpoint name to SetpointBounds instances. Each
        variable is sampled uniformly within its specified range.
    episode_duration_s :
        Duration of each episode in seconds.
    max_trials :
        Maximum number of episodes to evaluate during the run.
    reward_config :
        RewardConfig instance used for reward computation.
    """

    setpoint_bounds: Dict[str, SetpointBounds]
    episode_duration_s: float
    max_trials: int
    reward_config: RewardConfig


@dataclass
class RandomSearchState:
    """
    Mutable state for a random-search optimization run.

    Attributes
    ----------
    trials_run :
        Number of episodes that have been executed.
    best_result :
        Best EpisodeResult observed so far, or None if no episodes
        have been run.
    history :
        List of EpisodeResult instances in order of execution.
    """

    trials_run: int = 0
    best_result: Optional[EpisodeResult] = None
    history: List[EpisodeResult] = field(default_factory=list)


class RandomSearchOptimizer:
    """
    Random-search optimizer for selecting machine setpoints.

    The optimizer samples new setpoint configurations uniformly from
    given bounds, evaluates them via the provided measurement backend,
    and tracks the best-performing configuration according to the
    configured reward function.
    """

    def __init__(
        self,
        config: OptimizationConfig,
        measurement_backend: Callable[..., EpisodeResult],
    ) -> None:
        """
        Initialize the optimizer with configuration and backend.

        Parameters
        ----------
        config :
            OptimizationConfig describing bounds, episode duration,
            maximum number of trials, and reward configuration.
        measurement_backend :
            Callable used by run_episode to apply setpoints and obtain
            EpisodeMetrics. This is typically a thin wrapper around the
            simulator or database queries.
        """
        self._config = config
        self._state = RandomSearchState()
        self._measurement_backend = measurement_backend

    @property
    def state(self) -> RandomSearchState:
        """
        Return the current state of the optimization run.

        State includes number of trials, best result, and full history.
        """
        return self._state

    def _sample_setpoints(self) -> Dict[str, float]:
        """
        Sample a new setpoint configuration from the configured bounds.

        Each variable is sampled uniformly from its [minimum, maximum]
        interval. The caller can modify this behavior if needed, for
        example to use a different sampling distribution.
        """
        sample: Dict[str, float] = {}
        for name, bounds in self._config.setpoint_bounds.items():
            value = random.uniform(bounds.minimum, bounds.maximum)
            sample[name] = value
        return sample

    def step(self, context: Optional[Dict[str, Any]] = None) -> EpisodeResult:
        """
        Execute a single random-search step.

        A new set of setpoints is sampled, evaluated via run_episode,
        and the resulting EpisodeResult is integrated into the internal
        state. The best_result attribute is updated when the new episode
        yields a higher reward than all previous episodes.
        """
        setpoints = self._sample_setpoints()
        result = run_episode(
            setpoints=setpoints,
            episode_duration_s=self._config.episode_duration_s,
            reward_config=self._config.reward_config,
            measurement_backend=self._measurement_backend,
            context=context,
        )

        self._state.trials_run += 1
        self._state.history.append(result)
        if self._state.best_result is None or result.reward > self._state.best_result.reward:
            self._state.best_result = result

        return result

    def run(
        self,
        max_trials: Optional[int] = None,
        context: Optional[Dict[str, Any]] = None,
    ) -> RandomSearchState:
        """
        Run random search for a fixed number of trials.

        Parameters
        ----------
        max_trials :
            Optional override for the number of trials to execute. When
            None, the value from the configuration is used.
        context :
            Optional context dictionary passed to the measurement
            backend on each step.

        Returns
        -------
        RandomSearchState
            Final state after the requested number of trials. The best
            configuration is available via state.best_result.
        """
        limit = max_trials if max_trials is not None else self._config.max_trials
        while self._state.trials_run < limit:
            self.step(context=context)
        return self._state
