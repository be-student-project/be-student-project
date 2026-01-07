"""
Dynamic optimization target configuration.

Loads target mappings from configuration and provides methods
to compute metrics from any OPC UA tags dynamically.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger("insight.optimization.target_config")

# Default config path (can be overridden by env var)
CONFIG_PATH = os.getenv("OPTIMIZATION_CONFIG_PATH", "/app/optimization_config.json")


@dataclass
class TargetDefinition:
    """Definition of a single optimization target."""
    
    name: str
    enabled: bool = True
    weight: float = 0.0
    source_tag: str = ""
    source_type: str = "gauge"  # counter, gauge, boolean, computed
    description: str = ""
    calculation: str = "average"  # delta_per_minute, average, last_value, fraction_nonzero, threshold_fraction
    reference_value: float = 100.0
    threshold: float = 1.0
    direction: str = "maximize"  # maximize or minimize
    
    def is_penalty(self) -> bool:
        """Return True if this target should be minimized (is a penalty)."""
        return self.direction == "minimize"


@dataclass 
class TargetConfig:
    """Complete target configuration with all targets and weights."""
    
    targets: Dict[str, TargetDefinition] = field(default_factory=dict)
    custom_targets: Dict[str, TargetDefinition] = field(default_factory=dict)
    reward_weights: Dict[str, float] = field(default_factory=dict)
    hidden_parameters: List[str] = field(default_factory=list)
    
    def get_enabled_targets(self) -> Dict[str, TargetDefinition]:
        """Return only enabled targets (both standard and custom)."""
        enabled = {}
        for name, target in self.targets.items():
            if target.enabled and target.weight > 0:
                enabled[name] = target
        for name, target in self.custom_targets.items():
            if target.enabled and target.weight > 0:
                enabled[name] = target
        return enabled
    
    def get_required_tags(self) -> List[str]:
        """Return list of OPC UA tags needed for all enabled targets."""
        tags = []
        for target in self.get_enabled_targets().values():
            if target.source_tag and not target.source_tag.startswith("_"):
                tags.append(target.source_tag)
        return list(set(tags))
    
    def get_total_weight(self) -> float:
        """Return sum of all enabled target weights."""
        return sum(t.weight for t in self.get_enabled_targets().values())
    
    def normalize_weights(self) -> None:
        """Normalize all weights to sum to 1.0."""
        total = self.get_total_weight()
        if total > 0:
            for target in self.targets.values():
                target.weight = target.weight / total
            for target in self.custom_targets.values():
                target.weight = target.weight / total


def _parse_target_dict(name: str, data: Dict[str, Any]) -> TargetDefinition:
    """Parse a target definition from config dict."""
    return TargetDefinition(
        name=name,
        enabled=data.get("enabled", True),
        weight=data.get("weight", 0.0),
        source_tag=data.get("source_tag", ""),
        source_type=data.get("source_type", "gauge"),
        description=data.get("description", ""),
        calculation=data.get("calculation", "average"),
        reference_value=data.get("reference_value", 100.0),
        threshold=data.get("threshold", 1.0),
        direction=data.get("direction", "maximize"),
    )


def load_target_config(config_path: Optional[str] = None) -> TargetConfig:
    """
    Load target configuration from JSON file.
    
    Falls back to defaults if file not found.
    Supports ENV variable overrides for backward compatibility:
        - OPT_WEIGHT_THROUGHPUT
        - OPT_WEIGHT_ANOMALY
        - OPT_WEIGHT_SCRAP
    
    Note: Fields starting with '_' are treated as comments and ignored.
    """
    path = config_path or CONFIG_PATH
    config = TargetConfig()
    
    # Try to load from file
    if os.path.exists(path):
        try:
            with open(path, "r") as f:
                data = json.load(f)
            
            # Parse hidden parameters
            hidden = data.get("hidden_parameters", {})
            config.hidden_parameters = hidden.get("tags", [])
            
            # Parse standard targets (skip keys starting with '_' - those are comments)
            targets_data = data.get("optimization_targets", {}).get("targets", {})
            for name, target_dict in targets_data.items():
                if name.startswith("_"):
                    continue  # Skip comment/schema fields
                if not isinstance(target_dict, dict):
                    continue
                config.targets[name] = _parse_target_dict(name, target_dict)
            
            # Parse custom targets (skip keys starting with '_' - those are comments)
            custom_data = data.get("optimization_targets", {}).get("custom_targets", {})
            for name, target_dict in custom_data.items():
                if name.startswith("_"):
                    continue  # Skip comment/description fields
                if not isinstance(target_dict, dict):
                    continue
                config.custom_targets[name] = _parse_target_dict(name, target_dict)
            
            # Parse reward weights (only keys starting with 'w_')
            weights_data = data.get("reward_weights", {})
            config.reward_weights = {
                k: v for k, v in weights_data.items() 
                if k.startswith("w_") and isinstance(v, (int, float))
            }
            
            logger.info("Loaded target config from %s: %d targets, %d custom", 
                       path, len(config.targets), len(config.custom_targets))
                       
        except Exception as e:
            logger.warning("Failed to load target config from %s: %s", path, e)
    else:
        logger.info("No config file at %s, using defaults", path)
        config = _create_default_config()
    
    # Apply ENV variable overrides (backward compatibility)
    _apply_env_overrides(config)
    
    return config


def _create_default_config() -> TargetConfig:
    """Create default configuration matching legacy behavior."""
    config = TargetConfig()
    
    config.targets = {
        "throughput": TargetDefinition(
            name="throughput",
            enabled=True,
            weight=0.5,
            source_tag="BagCount",
            source_type="counter",
            description="Production rate (items per minute)",
            calculation="delta_per_minute",
            reference_value=100.0,
            direction="maximize",
        ),
        "anomaly_score": TargetDefinition(
            name="anomaly_score",
            enabled=True,
            weight=0.3,
            source_tag="_anomaly_engine",
            source_type="computed",
            description="ML-based anomaly detection score",
            calculation="average",
            threshold=1.0,
            direction="minimize",
        ),
        "scrap_rate": TargetDefinition(
            name="scrap_rate",
            enabled=True,
            weight=0.2,
            source_tag="_derived_from_anomaly",
            source_type="computed",
            description="Estimated scrap/waste rate",
            calculation="threshold_fraction",
            threshold=1.0,
            direction="minimize",
        ),
        "alarm_fraction": TargetDefinition(
            name="alarm_fraction",
            enabled=False,
            weight=0.0,
            source_tag="AlarmsActive",
            source_type="boolean",
            description="Fraction of time with active alarms",
            calculation="fraction_nonzero",
            direction="minimize",
        ),
    }
    
    config.reward_weights = {
        "w_throughput": 1.0,
        "w_anomaly": 2.0,
        "w_alarm": 2.0,
        "w_scrap": 1.5,
        "w_change": 0.25,
    }
    
    return config


def _apply_env_overrides(config: TargetConfig) -> None:
    """Apply ENV variable overrides for backward compatibility."""
    env_throughput = os.getenv("OPT_WEIGHT_THROUGHPUT")
    env_anomaly = os.getenv("OPT_WEIGHT_ANOMALY")
    env_scrap = os.getenv("OPT_WEIGHT_SCRAP")
    
    if env_throughput is not None:
        try:
            weight = float(env_throughput)
            if "throughput" in config.targets:
                config.targets["throughput"].weight = weight
                logger.info("Override throughput weight from ENV: %s", weight)
        except ValueError:
            pass
            
    if env_anomaly is not None:
        try:
            weight = float(env_anomaly)
            if "anomaly_score" in config.targets:
                config.targets["anomaly_score"].weight = weight
                logger.info("Override anomaly weight from ENV: %s", weight)
        except ValueError:
            pass
            
    if env_scrap is not None:
        try:
            weight = float(env_scrap)
            if "scrap_rate" in config.targets:
                config.targets["scrap_rate"].weight = weight
                logger.info("Override scrap weight from ENV: %s", weight)
        except ValueError:
            pass


class DynamicMetricsCalculator:
    """
    Calculates optimization metrics dynamically based on target configuration.
    
    This replaces hardcoded metric calculations with configurable mappings.
    """
    
    def __init__(self, target_config: TargetConfig):
        self.config = target_config
        self._initial_values: Dict[str, float] = {}
        
    def set_initial_values(self, telemetry: Dict[str, float]) -> None:
        """Capture initial values for counter-based calculations."""
        for target in self.config.get_enabled_targets().values():
            if target.source_type == "counter" and target.source_tag in telemetry:
                self._initial_values[target.source_tag] = telemetry[target.source_tag]
    
    def calculate_metric(
        self,
        target: TargetDefinition,
        samples: List[Dict[str, float]],
        duration_seconds: float,
        anomaly_scores: Optional[List[float]] = None,
    ) -> float:
        """
        Calculate a single metric based on its target definition.
        
        Args:
            target: Target definition with calculation type
            samples: List of telemetry samples
            duration_seconds: Episode duration for rate calculations
            anomaly_scores: Optional anomaly scores from ML engine
            
        Returns:
            Calculated metric value
        """
        if not samples:
            return 0.0 if target.direction == "maximize" else float("inf")
        
        tag = target.source_tag
        
        # Handle computed/special sources
        if tag.startswith("_"):
            if tag == "_anomaly_engine":
                if anomaly_scores:
                    return sum(anomaly_scores) / len(anomaly_scores)
                return 0.0
            elif tag == "_derived_from_anomaly":
                if anomaly_scores:
                    above_threshold = sum(1 for s in anomaly_scores if s > target.threshold)
                    return above_threshold / len(anomaly_scores)
                return 0.0
            else:
                logger.warning("Unknown computed source: %s", tag)
                return 0.0
        
        # Extract values for this tag from samples
        values = [s.get(tag, 0.0) for s in samples if tag in s]
        if not values:
            logger.warning("No samples found for tag %s", tag)
            return 0.0
        
        # Apply calculation method
        calc = target.calculation
        
        if calc == "delta_per_minute":
            # For counters: (final - initial) / duration_minutes
            initial = self._initial_values.get(tag, values[0])
            final = values[-1]
            duration_minutes = duration_seconds / 60.0
            if duration_minutes > 0:
                return (final - initial) / duration_minutes
            return 0.0
            
        elif calc == "average":
            return sum(values) / len(values)
            
        elif calc == "last_value":
            return values[-1]
            
        elif calc == "fraction_nonzero":
            nonzero = sum(1 for v in values if v > 0)
            return nonzero / len(values)
            
        elif calc == "threshold_fraction":
            above = sum(1 for v in values if v > target.threshold)
            return above / len(values)
            
        elif calc == "max":
            return max(values)
            
        elif calc == "min":
            return min(values)
            
        else:
            logger.warning("Unknown calculation method: %s", calc)
            return sum(values) / len(values)
    
    def calculate_all_metrics(
        self,
        samples: List[Dict[str, float]],
        duration_seconds: float,
        anomaly_scores: Optional[List[float]] = None,
    ) -> Dict[str, float]:
        """
        Calculate all enabled metrics.
        
        Returns:
            Dict mapping target name to calculated value
        """
        results = {}
        
        for name, target in self.config.get_enabled_targets().items():
            results[name] = self.calculate_metric(
                target, samples, duration_seconds, anomaly_scores
            )
            
        return results
    
    def calculate_reward(
        self,
        metrics: Dict[str, float],
        setpoint_change_penalty: float = 0.0,
    ) -> float:
        """
        Calculate combined reward from all metrics.
        
        Uses weighted combination of normalized metrics.
        Metrics with direction="minimize" are subtracted.
        """
        reward = 0.0
        
        for name, target in self.config.get_enabled_targets().items():
            if name not in metrics:
                continue
                
            value = metrics[name]
            weight = target.weight
            
            # Normalize by reference value if provided
            if target.reference_value > 0:
                normalized = value / target.reference_value
            else:
                normalized = value
            
            # Clamp to reasonable range
            normalized = max(-10.0, min(10.0, normalized))
            
            # Apply direction
            if target.direction == "maximize":
                reward += weight * normalized
            else:
                reward -= weight * normalized
        
        # Apply setpoint change penalty
        w_change = self.config.reward_weights.get("w_change", 0.25)
        reward -= w_change * setpoint_change_penalty
        
        return reward


# Global config instance (lazy loaded)
_config: Optional[TargetConfig] = None


def get_target_config() -> TargetConfig:
    """Get or create the global target configuration."""
    global _config
    if _config is None:
        _config = load_target_config()
    return _config


def reload_target_config() -> TargetConfig:
    """Force reload of target configuration."""
    global _config
    _config = load_target_config()
    return _config
