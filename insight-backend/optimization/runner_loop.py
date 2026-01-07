"""
Continuous optimization runner.

Runs optimization episodes in the background, similar to AnomalyAdvisor,
and writes suggestions to OPC UA Advisor nodes.
"""

from __future__ import annotations

import asyncio
import logging
import os
import random
import socket
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from opcua import Client, ua

try:
    from config import (
        OPCUA_ENDPOINT,
        OPCUA_NS_INDEX,
        OPCUA_EQUIPMENT,
    )
except ImportError:
    OPCUA_ENDPOINT = os.getenv("OPCUA_ENDPOINT", "opc.tcp://localhost:4840")
    OPCUA_NS_INDEX = int(os.getenv("OPCUA_NS_INDEX", "2"))
    OPCUA_EQUIPMENT = ["Machine1"]

from .models import EpisodeMetrics, EpisodeResult
from .backend import OpcuaEpisodeBackend, MockEpisodeBackend, DEFAULT_BASELINE_SETPOINTS, DEFAULT_SAFETY_LIMITS
from .suggestions import (
    OptimizationSuggestions,
    SetpointSuggestion,
    generate_suggestions_local,
    format_suggestions_for_hmi,
    TAG_REGISTRY,
)

# Import database logger for automatic persistence
from .database_logger import get_logger

# Import Bayesian optimizer (optional dependency)
try:
    from .bayesian import (
        BayesianOptimizer,
        BayesianOptimizerConfig,
        infer_bounds_from_safety_limits,
        SKOPT_AVAILABLE,
    )
except ImportError:
    SKOPT_AVAILABLE = False
    BayesianOptimizer = None  # type: ignore
    BayesianOptimizerConfig = None  # type: ignore
    infer_bounds_from_safety_limits = None  # type: ignore

logger = logging.getLogger("insight.optimization.runner_loop")

# Environment configuration
OPTIMIZATION_ENABLED = os.getenv("OPTIMIZATION_ENABLED", "on").lower() in ("on", "true", "1")
OPTIMIZATION_INTERVAL_SEC = float(os.getenv("OPTIMIZATION_INTERVAL_SEC", "300.0"))
OPTIMIZATION_EPISODE_DURATION_SEC = float(os.getenv("OPTIMIZATION_EPISODE_DURATION_SEC", "30.0"))
OPTIMIZATION_WARMUP_SEC = float(os.getenv("OPTIMIZATION_WARMUP_SEC", "5.0"))
OPTIMIZATION_MODE = os.getenv("OPTIMIZATION_MODE", "bayesian")  # bayesian, explore, exploit, balanced
OPTIMIZATION_WRITE_SUGGESTIONS = os.getenv("OPTIMIZATION_WRITE_SUGGESTIONS", "on").lower() in ("on", "true", "1")
OPTIMIZATION_COOLDOWN_SEC = float(os.getenv("OPTIMIZATION_COOLDOWN_SEC", "600.0"))
OPTIMIZATION_STATE_PATH = os.getenv("OPTIMIZATION_STATE_PATH", "/tmp/bayesian_optimizer_state.pkl")


def _parse_endpoint(url: str) -> tuple[str, int]:
    """Parse an OPC UA endpoint URL into host and port."""
    u = urlparse(url)
    host = u.hostname or ""
    port = u.port or 4840
    return host, port


def _host_resolves(host: str, port: int) -> bool:
    """Check whether a host:port is DNS-resolvable."""
    try:
        socket.getaddrinfo(host, port)
        return True
    except OSError:
        return False


@dataclass
class OptimizationState:
    """
    Persistent state for the optimization runner.

    Tracks the best known configuration, recent episodes, and timing.
    """
    best_result: Optional[EpisodeResult] = None
    best_setpoints: Dict[str, float] = field(default_factory=dict)
    current_setpoints: Dict[str, float] = field(default_factory=dict)
    baseline_setpoints: Dict[str, float] = field(default_factory=lambda: dict(DEFAULT_BASELINE_SETPOINTS))
    
    episodes_run: int = 0
    total_reward: float = 0.0
    last_episode_ts: float = 0.0
    last_suggestion_ts: float = 0.0
    
    history: List[EpisodeResult] = field(default_factory=list)
    max_history: int = 100
    
    def add_episode(self, result: EpisodeResult) -> None:
        """Record an episode result."""
        self.episodes_run += 1
        self.total_reward += result.reward
        self.last_episode_ts = time.time()
        self.history.append(result)
        
        # Trim history
        if len(self.history) > self.max_history:
            self.history = self.history[-self.max_history:]
        
        # Update best
        if self.best_result is None or result.reward > self.best_result.reward:
            self.best_result = result
            self.best_setpoints = dict(result.setpoints)
            logger.info(
                "New best episode: reward=%.3f, setpoints=%s",
                result.reward,
                result.setpoints,
            )


class OptimizationRunner:
    """
    Continuous optimization runner that runs in the background.

    Similar to AnomalyAdvisor, this component:
    - Connects to OPC UA simulator
    - Periodically runs optimization episodes
    - Generates setpoint suggestions
    - Writes suggestions to Advisor OPC UA nodes

    Configuration via environment:
    - OPTIMIZATION_ENABLED: on/off
    - OPTIMIZATION_INTERVAL_SEC: seconds between episodes
    - OPTIMIZATION_MODE: explore, exploit, balanced
    - OPTIMIZATION_WRITE_SUGGESTIONS: write to OPC UA
    """

    def __init__(self, engine: Any = None) -> None:
        """
        Initialize the optimization runner.

        Parameters
        ----------
        engine :
            Anomaly detection engine (optional, for scoring).
        """
        self.engine = engine
        self._state = OptimizationState()
        self._backend: Optional[OpcuaEpisodeBackend] = None
        self._client: Optional[Client] = None
        self._advisor_nodes: Dict[str, Dict[str, Any]] = {}
        
        self._task: Optional[asyncio.Task] = None
        self._stop_event = asyncio.Event()
        self._ready = False
        
        # Infer optimization bounds from safety limits (with 10% margin)
        # These will adapt over time as the system learns
        if SKOPT_AVAILABLE and infer_bounds_from_safety_limits is not None:
            self._bounds = infer_bounds_from_safety_limits(
                DEFAULT_SAFETY_LIMITS,
                margin_factor=0.9,  # Start with 10% margin from safety limits
            )
            logger.info("Inferred initial optimization bounds from safety limits: %s", self._bounds)
        else:
            # Fallback to basic bounds if Bayesian not available
            self._bounds = {
                "ChuckSpeedRPM": (70.0, 150.0),
                "AxisInfeedNip": (30.0, 80.0),
                "AxisSeparationNip": (30.0, 80.0),
                "AxisWindingBelt": (30.0, 80.0),
                "Web1": (50.0, 150.0),
                "Web2": (50.0, 150.0),
                "DualMode": (0.0, 1.0),
                "LayOn": (0.0, 1.0),
                "TapeLength": (50.0, 200.0),
                "WaitOffset": (0.0, 100.0),
            }
        
        # Initialize Bayesian optimizer if available
        self._bayesian_optimizer: Optional[Any] = None
        if SKOPT_AVAILABLE and BayesianOptimizer is not None and OPTIMIZATION_MODE == "bayesian":
            try:
                # Create adaptive optimizer that learns from episodes
                from .bayesian import create_optimizer
                self._bayesian_optimizer = create_optimizer(
                    parameter_bounds=self._bounds,
                    acq_func="EI",  # Expected Improvement
                    n_initial_points=5,  # Random samples before using GP
                    state_path=OPTIMIZATION_STATE_PATH,
                    adaptive_bounds=True,  # Learn optimal bounds from data
                    adaptive_acq_params=True,  # Adapt exploration/exploitation
                    adaptive_reward_weights=True,  # Learn optimal objective weights
                    bounds_expansion_factor=1.15,  # 15% expansion around good regions
                )
                logger.info(
                    "Adaptive Bayesian optimizer initialized with %d parameters",
                    len(self._bounds)
                )
                logger.info("Adaptive features: bounds=True, acq_params=True, reward_weights=True")
            except Exception as e:
                logger.warning("Failed to initialize Bayesian optimizer: %s. Falling back to random.", e)
                self._bayesian_optimizer = None
        elif OPTIMIZATION_MODE == "bayesian" and not SKOPT_AVAILABLE:
            logger.warning(
                "Bayesian optimization requested but scikit-optimize not installed. "
                "Install with: pip install scikit-optimize"
            )
        
        # Initialize database logger for automatic persistence
        equipment_id = OPCUA_EQUIPMENT[0] if OPCUA_EQUIPMENT else "Machine1"
        self._db_logger = get_logger(equipment_id=equipment_id)

    @property
    def state(self) -> OptimizationState:
        """Get the current optimization state."""
        return self._state

    @property
    def is_running(self) -> bool:
        """Check if the runner is active."""
        return self._task is not None and not self._task.done()

    async def start(self) -> None:
        """Start the background optimization loop."""
        print(f"=== OptimizationRunner.start() called, OPTIMIZATION_ENABLED={OPTIMIZATION_ENABLED} ===", flush=True)
        if not OPTIMIZATION_ENABLED:
            print(f"=== Optimization disabled ===", flush=True)
            logger.info("Optimization runner disabled (OPTIMIZATION_ENABLED=off)")
            return

        if self._task and not self._task.done():
            print(f"=== Task already running ===", flush=True)
            return

        self._stop_event.clear()
        self._task = asyncio.create_task(
            self._run_loop(),
            name="optimization-runner",
        )
        print(f"=== Optimization task created, starting loop ===", flush=True)
        logger.info("Optimization runner started")

    async def stop(self) -> None:
        """Stop the optimization runner."""
        self._stop_event.set()
        
        if self._task:
            try:
                await asyncio.wait_for(self._task, timeout=10.0)
            except asyncio.TimeoutError:
                self._task.cancel()
            self._task = None

        if self._backend:
            try:
                self._backend.disconnect()
            except Exception:
                pass
            self._backend = None

        if self._client:
            try:
                self._client.disconnect()
            except Exception:
                pass
            self._client = None

        self._ready = False
        logger.info("Optimization runner stopped")

    async def _run_loop(self) -> None:
        """Main background loop."""
        host, port = _parse_endpoint(OPCUA_ENDPOINT)
        told_waiting = False

        while not self._stop_event.is_set():
            # Wait for endpoint to be available
            if not _host_resolves(host, port):
                if not told_waiting:
                    logger.info(
                        "Optimization: waiting for OPC UA endpoint: %s",
                        OPCUA_ENDPOINT,
                    )
                    told_waiting = True
                await asyncio.sleep(5.0)
                continue

            told_waiting = False

            try:
                # Connect backend
                if self._backend is None:
                    await self._connect_backend()

                # Connect for advisor node writes
                if self._client is None and OPTIMIZATION_WRITE_SUGGESTIONS:
                    await self._connect_advisor_client()

                # Run one optimization cycle
                await self._run_optimization_cycle()

                # Wait for next interval
                await asyncio.sleep(OPTIMIZATION_INTERVAL_SEC)

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.exception("Optimization loop error: %s", e)
                # Reset connections on error
                self._backend = None
                self._client = None
                self._ready = False
                await asyncio.sleep(10.0)

    async def _connect_backend(self) -> None:
        """Connect the episode backend."""
        backend = OpcuaEpisodeBackend(
            endpoint=OPCUA_ENDPOINT,
            engine=self.engine,
            equipment_id=OPCUA_EQUIPMENT[0] if OPCUA_EQUIPMENT else "Machine1",
            ns_index=OPCUA_NS_INDEX,
        )
        
        # Run blocking connect in executor
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, lambda: backend.connect(wait_for_available=False))
        
        self._backend = backend
        logger.info("Optimization backend connected")

    async def _connect_advisor_client(self) -> None:
        """Connect a separate client for writing to Advisor nodes."""
        client = Client(OPCUA_ENDPOINT)
        
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, client.connect)
        
        self._client = client
        
        # Discover advisor nodes
        await loop.run_in_executor(None, self._discover_advisor_nodes)
        
        self._ready = True
        logger.info("Optimization advisor client connected")

    def _find_child_by_name(self, parent: Any, name: str) -> Any:
        """Find a child node by browse name."""
        for child in parent.get_children():
            try:
                if child.get_browse_name().Name == name:
                    return child
            except Exception:
                continue
        raise KeyError(name)

    def _discover_advisor_nodes(self) -> None:
        """Discover Optimizer OPC UA nodes for each equipment."""
        if not self._client:
            return

        root = self._client.get_root_node()
        machines = root.get_child(["0:Objects", f"{OPCUA_NS_INDEX}:Machines"])

        self._advisor_nodes.clear()

        for eq_name in OPCUA_EQUIPMENT:
            try:
                machine = machines.get_child([f"{OPCUA_NS_INDEX}:{eq_name}"])
                optimizer = self._find_child_by_name(machine, "Optimizer")
                
                self._advisor_nodes[eq_name] = {
                    "available": self._find_child_by_name(optimizer, "SuggestionAvailable"),
                    "target_tag": self._find_child_by_name(optimizer, "TargetTag"),
                    "target_id": self._find_child_by_name(optimizer, "TargetID"),
                    "value": self._find_child_by_name(optimizer, "SuggestedValue"),
                    "message": self._find_child_by_name(optimizer, "SuggestionMessage"),
                    "confidence": self._find_child_by_name(optimizer, "Confidence"),
                    "severity": self._find_child_by_name(optimizer, "Severity"),
                    "episode_count": self._find_child_by_name(optimizer, "EpisodeCount"),
                    "best_reward": self._find_child_by_name(optimizer, "BestReward"),
                    "accept": self._find_child_by_name(optimizer, "AcceptCommand"),
                }
                logger.info("Discovered Optimizer nodes for %s", eq_name)
            except Exception as e:
                logger.warning("No Optimizer nodes for %s: %s", eq_name, e)

    def _check_optimization_enabled_flag(self) -> bool:
        """
        Check if optimization is enabled via the Optimizer.OptimizationEnabled OPC UA flag.
        
        Returns True if enabled, False if disabled.
        Defaults to False (disabled) if flag cannot be read - optimization must be explicitly enabled.
        """
        if not self._ready or not self._client:
            return False  # Default to disabled if not connected yet - must be explicitly enabled
        
        equipment_id = OPCUA_EQUIPMENT[0] if OPCUA_EQUIPMENT else "Machine1"
        
        try:
            root = self._client.get_root_node()
            machines = root.get_child(["0:Objects", f"{OPCUA_NS_INDEX}:Machines"])
            machine = machines.get_child([f"{OPCUA_NS_INDEX}:{equipment_id}"])
            optimizer = self._find_child_by_name(machine, "Optimizer")
            enabled_node = self._find_child_by_name(optimizer, "OptimizationEnabled")
            
            enabled = bool(enabled_node.get_value())
            return enabled
        except Exception as e:
            logger.debug("Could not read OptimizationEnabled flag: %s", e)
            return False  # Default to disabled on error - must be explicitly enabled

    async def _run_optimization_cycle(self) -> None:
        """Run one optimization cycle: episode + suggestions."""
        if not self._backend:
            return

        equipment_id = OPCUA_EQUIPMENT[0] if OPCUA_EQUIPMENT else "Machine1"
        
        # Check if optimization is enabled via OPC UA flag
        if self._check_optimization_enabled_flag() is False:
            logger.debug("Optimization disabled via OptimizationEnabled flag, skipping episode")
            return

        # Generate setpoints for this episode
        setpoints = self._generate_setpoints()
        self._state.current_setpoints = setpoints

        print(f"\n=== EPISODE {self._state.episodes_run + 1}: Starting with setpoints {setpoints} ===", flush=True)
        logger.info(
            "Running optimization episode %d: %s",
            self._state.episodes_run + 1,
            setpoints,
        )

        # Ensure backend is connected
        if self._backend is None:
            logger.error("Backend not connected, cannot run episode")
            return

        # Run episode in executor (blocking OPC UA)
        backend = self._backend  # Local reference for lambda
        loop = asyncio.get_event_loop()
        try:
            result = await loop.run_in_executor(
                None,
                lambda: backend.run_episode(
                    setpoints=setpoints,
                    episode_duration_s=OPTIMIZATION_EPISODE_DURATION_SEC,
                    warmup_s=OPTIMIZATION_WARMUP_SEC,
                ),
            )
        except Exception as e:
            logger.error("Episode failed: %s", e)
            return

        # Record result in state
        self._state.add_episode(result)

        # Log episode to database
        self._db_logger.log_episode(
            episode=result,
            episode_number=self._state.episodes_run,
            optimizer_observations=self._bayesian_optimizer.n_observations if self._bayesian_optimizer else 0,
            exploration_mode=OPTIMIZATION_MODE,
        )

        # Update Bayesian optimizer with observation
        if self._bayesian_optimizer is not None:
            self._bayesian_optimizer.tell_episode(result)
            
            # Periodically save state
            if self._state.episodes_run % 5 == 0:
                try:
                    self._bayesian_optimizer.save_state()
                    # Also save to database
                    self._db_logger.save_optimizer_state(
                        optimizer=self._bayesian_optimizer,
                        notes=f"Auto-save after episode {self._state.episodes_run}"
                    )
                except Exception as e:
                    logger.debug("Failed to save optimizer state: %s", e)

        print(f"=== EPISODE {self._state.episodes_run} COMPLETE: reward={result.reward:.3f}, throughput={result.metrics.throughput_per_minute:.1f}/min, anomaly={result.metrics.avg_anomaly_score:.3f} ===", flush=True)
        logger.info(
            "Episode %d complete: reward=%.3f, throughput=%.1f/min, anomaly=%.3f",
            self._state.episodes_run,
            result.reward,
            result.metrics.throughput_per_minute,
            result.metrics.avg_anomaly_score,
        )

        # Log Bayesian optimizer info
        if self._bayesian_optimizer is not None:
            best_params, best_reward = self._bayesian_optimizer.get_best()
            if best_params:
                logger.info(
                    "Bayesian optimizer: %d observations, best_reward=%.3f",
                    self._bayesian_optimizer.n_observations,
                    best_reward,
                )

        # Generate and write suggestions
        if OPTIMIZATION_WRITE_SUGGESTIONS:
            # Check cooldown
            now = time.time()
            if now - self._state.last_suggestion_ts >= OPTIMIZATION_COOLDOWN_SEC:
                # Get episode history from Bayesian optimizer if available
                episode_history = None
                if self._bayesian_optimizer is not None:
                    episode_history = self._bayesian_optimizer._episode_history
                
                suggestions = await generate_suggestions_local(
                    equipment_id=equipment_id,
                    current_metrics=result.metrics,
                    current_setpoints=setpoints,
                    baseline_setpoints=self._state.baseline_setpoints,
                    optimization_goal="balanced",
                    best_result=self._state.best_result,
                    episode_history=episode_history,
                )
                
                if suggestions.suggestions:
                    await self._write_suggestions(equipment_id, suggestions)
                    self._state.last_suggestion_ts = now
                    
                    # Log suggestions to database
                    for sug in suggestions.suggestions:
                        # Skip suggestions with NULL suggested_value
                        if sug.suggested_value is None:
                            logger.warning(
                                f"Skipping suggestion for {sug.target_tag}: suggested_value is None"
                            )
                            continue
                        
                        # Calculate expected reward (simple estimate)
                        expected_reward = result.reward + (sug.confidence * 10.0)
                        
                        self._db_logger.log_suggestion(
                            target_parameter=sug.target_tag,
                            suggested_value=sug.suggested_value,
                            confidence=sug.confidence,
                            severity=suggestions.severity,  # From parent OptimizationSuggestions
                            reason=sug.rationale,  # SetpointSuggestion uses 'rationale' not 'reason'
                            analysis=sug.short_text,  # Use short_text as analysis
                            current_value=sug.current_value or setpoints.get(sug.target_tag),
                            episode_id=result.episode_id,
                            expected_reward=expected_reward,
                        )

    def _generate_setpoints(self) -> Dict[str, float]:
        """
        Generate setpoints for the next episode based on mode.

        Modes:
        - bayesian: Use Gaussian Process with Expected Improvement (default)
        - explore: Random sampling within bounds
        - exploit: Small perturbations around best known
        - balanced: Mix of explore and exploit
        """
        mode = OPTIMIZATION_MODE.lower()

        # Use Bayesian optimization if available
        if mode == "bayesian" and self._bayesian_optimizer is not None:
            try:
                setpoints = self._bayesian_optimizer.ask()
                logger.debug(
                    "Bayesian optimizer suggests (obs=%d): %s",
                    self._bayesian_optimizer.n_observations,
                    setpoints,
                )
                return setpoints
            except RuntimeError as e:
                # Handle case where model hasn't been fit yet - fall back to random exploration
                logger.warning("Bayesian optimizer not ready (%s), using random exploration", e)
                mode = "explore"

        # Fallback modes
        if self._state.best_setpoints and mode in ("exploit", "balanced"):
            # Start from best known
            base = dict(self._state.best_setpoints)
            
            if mode == "exploit" or (mode == "balanced" and random.random() > 0.3):
                # Small perturbations (±10%)
                for tag in base:
                    if tag in self._bounds:
                        lo, hi = self._bounds[tag]
                        delta = (hi - lo) * 0.1 * random.uniform(-1, 1)
                        base[tag] = max(lo, min(hi, base[tag] + delta))
                return base

        # Explore: random within bounds
        setpoints = {}
        for tag, (lo, hi) in self._bounds.items():
            setpoints[tag] = round(random.uniform(lo, hi), 1)
        return setpoints

    async def _write_suggestions(
        self,
        equipment_id: str,
        suggestions: OptimizationSuggestions,
    ) -> None:
        """Write optimization suggestions to OPC UA Optimizer nodes."""
        if not self._ready or equipment_id not in self._advisor_nodes:
            return

        nodes = self._advisor_nodes[equipment_id]
        hmi_data = format_suggestions_for_hmi(suggestions)
        
        # Get primary suggestion for confidence
        primary_suggestion = suggestions.get_primary_suggestion()
        confidence = primary_suggestion.confidence if primary_suggestion else 0.5

        loop = asyncio.get_event_loop()

        def _write():
            try:
                nodes["available"].set_value(
                    ua.Variant(bool(hmi_data["available"]), ua.VariantType.Boolean)
                )
                nodes["target_tag"].set_value(
                    ua.Variant(str(hmi_data["target_tag"]), ua.VariantType.String)
                )
                nodes["target_id"].set_value(
                    ua.Variant(int(hmi_data["target_id"]), ua.VariantType.Int16)
                )
                nodes["value"].set_value(
                    ua.Variant(float(hmi_data["value"]), ua.VariantType.Double)
                )
                nodes["message"].set_value(
                    ua.Variant(str(hmi_data["message"]), ua.VariantType.String)
                )
                nodes["confidence"].set_value(
                    ua.Variant(float(confidence), ua.VariantType.Double)
                )
                nodes["severity"].set_value(
                    ua.Variant(str(suggestions.severity), ua.VariantType.String)
                )
                nodes["episode_count"].set_value(
                    ua.Variant(int(self._state.episodes_run), ua.VariantType.Int32)
                )
                # Best reward from Bayesian optimizer or state
                best_reward = 0.0
                if self._bayesian_optimizer:
                    _, best_reward = self._bayesian_optimizer.get_best()
                elif self._state.best_result:
                    best_reward = self._state.best_result.reward
                nodes["best_reward"].set_value(
                    ua.Variant(float(best_reward), ua.VariantType.Double)
                )
                nodes["accept"].set_value(
                    ua.Variant(False, ua.VariantType.Boolean)
                )
                
                print(f"\n*** OPTIMIZATION SUGGESTION WRITTEN ***\n  Equipment: {equipment_id}\n  Target: {hmi_data['target_tag']} -> {hmi_data['value']:.2f}\n  Message: {hmi_data['message']}\n  Confidence: {confidence:.2f}\n  Severity: {suggestions.severity}\n  Episode: {self._state.episodes_run}\n  Best Reward: {best_reward:.3f}\n", flush=True)
                logger.info(
                    "Wrote optimization suggestion for %s: %s -> %.2f (confidence=%.2f, severity=%s, episode=%d)",
                    equipment_id,
                    hmi_data["target_tag"],
                    hmi_data["value"],
                    confidence,
                    suggestions.severity,
                    self._state.episodes_run,
                )
            except Exception as e:
                logger.error("Failed to write suggestions: %s", e)

        await loop.run_in_executor(None, _write)

    def _read_optimization_enabled_from_opcua(self) -> Optional[bool]:
        """
        Read the OptimizationEnabled flag directly from OPC UA.
        
        This creates a temporary connection if the runner isn't connected,
        ensuring we always get the real value from the simulator.
        
        Returns:
            True/False based on OPC UA value, or None if cannot read.
        """
        # First try using existing connection
        if self._ready and self._client:
            return self._check_optimization_enabled_flag()
        
        # Create temporary connection to read the value
        try:
            from opcua import Client
            temp_client = Client(OPCUA_ENDPOINT)
            temp_client.connect()
            
            try:
                root = temp_client.get_root_node()
                machines = root.get_child(["0:Objects", f"{OPCUA_NS_INDEX}:Machines"])
                equipment_id = OPCUA_EQUIPMENT[0] if OPCUA_EQUIPMENT else "Machine1"
                machine = machines.get_child([f"{OPCUA_NS_INDEX}:{equipment_id}"])
                optimizer = self._find_child_by_name(machine, "Optimizer")
                enabled_node = self._find_child_by_name(optimizer, "OptimizationEnabled")
                enabled = bool(enabled_node.get_value())
                return enabled
            finally:
                temp_client.disconnect()
                
        except Exception as e:
            logger.debug("Could not read OptimizationEnabled from OPC UA: %s", e)
            return None

    def get_status(self) -> Dict[str, Any]:
        """Get current optimization status for API."""
        # Read the real-time OPC UA flag (creates temp connection if needed)
        opcua_enabled = self._read_optimization_enabled_from_opcua()
        
        return {
            "enabled": opcua_enabled if opcua_enabled is not None else False,
            "env_enabled": OPTIMIZATION_ENABLED,
            "running": self.is_running,
            "ready": self._ready,
            "mode": OPTIMIZATION_MODE,
            "interval_sec": OPTIMIZATION_INTERVAL_SEC,
            "episodes_run": self._state.episodes_run,
            "best_reward": self._state.best_result.reward if self._state.best_result else None,
            "best_setpoints": self._state.best_setpoints or None,
            "current_setpoints": self._state.current_setpoints or None,
            "last_episode_ts": self._state.last_episode_ts or None,
        }
