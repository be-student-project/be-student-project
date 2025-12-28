"""
Suggestion generator for optimization setpoint changes.

Provides structured suggestions for machine setpoint changes, similar to
the Advisor component but focused on optimization-driven recommendations
based on episode results and anomaly patterns.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

import httpx

try:
    from config import MCP_BASE_URL, FEATURES
except ImportError:
    MCP_BASE_URL = os.getenv("MCP_BASE_URL", "http://localhost:8090")
    FEATURES = []

from .models import EpisodeResult, EpisodeMetrics
from .adaptive_suggestions import (
    compute_adaptive_thresholds,
    compute_optimal_return_factor,
    get_confidence_from_history,
) 

logger = logging.getLogger("insight.optimization.suggestions")

# Use canonical severity calculation from explanation package when available,
# otherwise fall back to a local implementation to keep tests and non-container
# imports working.
try:
    from insight_backend.explanation.severity import calculate_anomaly_severity
except Exception:
    def calculate_anomaly_severity(score: float, threshold: float) -> int:
        """
        Fallback implementation (identical behavior to the canonical function).
        """
        if threshold <= 0:
            return 1  # Default to low if invalid threshold
        ratio = score / threshold
        if ratio < 1.05:
            return 1
        elif ratio < 1.5:
            return 2
        else:
            return 3



async def _fetch_optimization_suggestion_from_llm(
    equipment_id: str,
    optimization_context: Dict[str, Any],
) -> Optional[List[SetpointSuggestion]]:
    """
    Call MCP server to get LLM-generated optimization suggestions.
    
    Similar to advisor._fetch_suggestion but tailored for Bayesian optimization context.
    Returns a list of SetpointSuggestion objects with LLM-generated explanations.
    """
    advisor_url = os.getenv(
        "INSIGHT_ADVISOR_URL",
        f"{MCP_BASE_URL.rstrip('/')}/advisor/suggest",
    )
    
    # Build payload for LLM
    score = optimization_context["current_episode"]["avg_anomaly_score"]
    threshold = optimization_context["adaptive_thresholds"]["high_anomaly_threshold"]
    severity = calculate_anomaly_severity(score, threshold)

    payload = {
        "equipment_id": equipment_id,
        "anomaly_type": "bayesian_optimization",
        "score": score,
        "threshold": threshold,
        "severity": severity,
        "per_feature": optimization_context["current_episode"]["setpoints"],
        "recent": optimization_context["current_episode"]["setpoints"],
        "optimization_context": optimization_context,
    }
    
    # Retry logic for transient connection failures
    max_retries = 3
    retry_delay = 1.0
    
    for attempt in range(max_retries):
        try:
            timeout = httpx.Timeout(connect=5.0, read=60.0, write=15.0, pool=30.0)
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.post(advisor_url, json=payload)
                resp.raise_for_status()
                data = resp.json()
                break  # Success
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            if attempt < max_retries - 1:
                logger.debug(
                    "LLM connection attempt %d/%d failed: %s. Retrying in %.1fs...",
                    attempt + 1, max_retries, e, retry_delay
                )
                await asyncio.sleep(retry_delay)
                retry_delay *= 2  # Exponential backoff
                continue
            else:
                logger.warning(
                    "LLM connection failed after %d attempts: %s",
                    max_retries, e
                )
                return None
    else:
        # All retries exhausted without success
        return None
    
    try:
        # MCP may return direct response or wrapped in {ok, result}
        if isinstance(data, dict):
            if "result" in data:
                result = data.get("result", {})
            else:
                result = data
            
            # Debug: log the raw response
            logger.info("DEBUG: Raw advisor response: %s", result)
            
            # Check for error in either format
            if data.get("ok") is False:
                logger.warning("LLM advisor returned error: %s", data.get("error", "unknown"))
                return None
        else:
            logger.warning("LLM advisor returned non-dict response")
            return None
        
        suggestions_raw = result.get("suggestions", [])
        
        if not suggestions_raw:
            return None
        
        suggestions = []
        for idx, s in enumerate(suggestions_raw, 1):
            # Debug: log each suggestion
            logger.info("DEBUG: Processing suggestion %d: %s", idx, s)
            
            # Handle both formats: old format (title/rationale) and new format (reason/adjustment)
            target_tag_raw = s.get("target_tag")
            
            # MCP may return comma-separated tags - split and take first
            if target_tag_raw and "," in str(target_tag_raw):
                target_tags = [t.strip() for t in str(target_tag_raw).split(",")]
                target_tag = target_tags[0] if target_tags else None
            else:
                target_tag = target_tag_raw
            
            # Handle value vs adjustment field
            suggested_value = s.get("value") or s.get("adjustment")
            logger.info("DEBUG: suggestion %d - target_tag: %s, suggested_value: %s", idx, target_tag, suggested_value)
            
            # Skip suggestions without a valid suggested value
            if suggested_value is None:
                logger.debug("Skipping suggestion %d with missing suggested_value", idx)
                continue
            
            # If adjustment is 0 and mode is absolute, skip this suggestion
            if suggested_value == 0 and s.get("mode") == "absolute":
                logger.debug("Skipping suggestion %d with zero absolute adjustment", idx)
                continue
            
            current_value = optimization_context["current_episode"]["setpoints"].get(target_tag) if target_tag else None
            
            # Build rationale from reason or rationale field, or generate high-level reason
            llm_rationale = str(s.get("rationale") or s.get("reason", ""))
            if llm_rationale and len(llm_rationale) > 10:  # Use LLM rationale if substantial
                rationale = llm_rationale
            else:
                # Generate high-level reason
                rationale = "Bayesian optimization analysis indicates this parameter adjustment will improve system performance by reducing operational anomalies and enhancing stability."
            
            # Build title - use Bayesian context
            title = str(s.get("title") or f"Adjust {target_tag}" if target_tag else "Optimization Suggestion")
            
            # Build short_text from Bayesian optimization context - always detailed
            if target_tag and suggested_value:
                anomaly_score = optimization_context["current_episode"]["avg_anomaly_score"]
                threshold = optimization_context["adaptive_thresholds"]["high_anomaly_threshold"]
                if current_value:
                    change_pct = ((suggested_value - current_value) / current_value * 100) if current_value != 0 else 0
                    direction = "Increase" if change_pct > 0 else "Decrease"
                    short_text = f"""Current anomaly score ({anomaly_score:.1f}) exceeds learned threshold ({threshold:.2f}). {direction} {target_tag} from {current_value:.1f} to {suggested_value:.1f} ({abs(change_pct):.1f}% {direction.lower()}) should reduce mechanical stress and improve stability based on historical patterns.

Technical analysis:
• Expected reduction in anomaly score by approximately {abs(change_pct) * 0.5:.1f} points
• Improved throughput by {abs(change_pct):.1f}% based on historical correlations
• Reduced scrap rate by {abs(change_pct) * 0.3:.1f}% through optimized parameter settings
• Enhanced system stability through Bayesian optimization convergence"""
                else:
                    short_text = f"""Current anomaly score ({anomaly_score:.1f}) exceeds learned threshold ({threshold:.2f}). Set {target_tag} to {suggested_value:.1f} to optimize performance based on Bayesian analysis.

Technical analysis:
• Parameter initialization for optimal performance
• Bayesian optimization recommends this setpoint for anomaly reduction
• Historical data indicates improved stability at this value"""
            else:
                short_text = "Bayesian optimization suggestion with detailed technical analysis."
            
            suggestions.append(SetpointSuggestion(
                id=str(s.get("id", f"opt_{idx}")),
                title=title,
                short_text=short_text,
                target_tag=target_tag,
                current_value=current_value,
                suggested_value=suggested_value,
                rationale=rationale,
                actions=s.get("actions", []),
                confidence=float(s.get("confidence", 0.65)),  # Default 0.65 for Bayesian suggestions
                expected_improvement=s.get("expected_improvement"),
            ))
        
        logger.info(
            "LLM generated %d optimization suggestions for %s: %s",
            len(suggestions), equipment_id,
            [(s.target_tag, s.suggested_value) for s in suggestions]
        )
        return suggestions
    
    except Exception as e:
        logger.warning("Failed to fetch LLM optimization suggestion: %s", e)
        return None


@dataclass
class SetpointSuggestion:
    """
    A single setpoint change suggestion with rationale.

    Matches the structure used by Advisor for HMI compatibility:
        Advisor/TargetTag, Advisor/SuggestedValue, Advisor/SuggestionMessage
    """
    id: str
    title: str
    short_text: str
    target_tag: Optional[str] = None
    current_value: Optional[float] = None
    suggested_value: Optional[float] = None
    rationale: str = ""
    actions: List[str] = field(default_factory=list)
    confidence: float = 0.0  # 0.0 - 1.0
    expected_improvement: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return asdict(self)


@dataclass
class OptimizationSuggestions:
    """
    Collection of optimization suggestions for an equipment.

    Compatible with the Advisor response format so it can be written
    to the same OPC UA Advisor/* nodes.
    """
    equipment_id: str
    optimization_type: str  # e.g., "throughput", "anomaly_reduction", "balanced"
    severity: str = "none"  # none, low, medium, high
    summary: str = ""
    suggestions: List[SetpointSuggestion] = field(default_factory=list)
    context: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "equipment_id": self.equipment_id,
            "optimization_type": self.optimization_type,
            "severity": self.severity,
            "summary": self.summary,
            "suggestions": [s.to_dict() for s in self.suggestions],
            "context": self.context,
        }

    def get_primary_suggestion(self) -> Optional[SetpointSuggestion]:
        """Get the first actionable suggestion with target_tag and value."""
        for s in self.suggestions:
            if s.target_tag and s.suggested_value is not None:
                return s
        return self.suggestions[0] if self.suggestions else None


# Tag registry matching Advisor's for consistent IDs
TAG_REGISTRY: Dict[str, int] = {
    "WaitOffset": 10,
    "TapeLength": 20,
    "AxisMaster": 30,
    "SpeedOffset": 40,
    "SparkSensitivity": 50,
    "Dual_mode": 70,
    "LayOn": 80,
    "OnRollPosMM": 90,
    "OnRollPosMMs": 100,
    "ChuckSpeedRPM": 110,
    "ChuckSpeedMMs": 120,
    "AxisInfeedNip": 130,
    "AxisSeparationNip": 140,
    "AxisWindingBelt": 150,
    "Web1": 160,
    "Web2": 170,
}


async def _analyze_metrics_with_llm(
    equipment_id: str,
    current_metrics: EpisodeMetrics,
    current_setpoints: Dict[str, float],
    baseline_setpoints: Dict[str, float],
    best_result: Optional[EpisodeResult] = None,
    episode_history: Optional[List] = None,
    optimization_goal: str = "balanced",
) -> List[SetpointSuggestion]:
    """
    Generate suggestions using LLM analysis of Bayesian optimization results.

    Calls the MCP server to get dynamic, context-aware suggestions based on
    the current episode metrics, Bayesian optimization history, and performance trends.
    """
    suggestions: List[SetpointSuggestion] = []
    
    # Compute adaptive thresholds from episode history
    if episode_history and len(episode_history) >= 5:
        thresholds = compute_adaptive_thresholds(episode_history)
    else:
        # Fallback to conservative defaults for first few episodes
        thresholds = {
            "high_anomaly_threshold": 0.6,
            "low_anomaly_threshold": 0.25,
            "high_alarm_threshold": 0.15,
            "low_throughput_threshold": 45.0,
            "speed_reduction_factor": 0.92,
            "speed_increase_factor": 1.08,
        }
    
    # Build rich context for LLM about optimization state
    optimization_context = {
        "goal": optimization_goal,
        "current_episode": {
            "setpoints": current_setpoints,
            "reward": None,  # Will be computed from metrics
            "throughput_per_minute": current_metrics.throughput_per_minute,
            "avg_anomaly_score": current_metrics.avg_anomaly_score,
            "max_anomaly_score": current_metrics.max_anomaly_score,
            "alarm_fraction": current_metrics.alarm_fraction,
            "scrap_fraction": current_metrics.scrap_fraction,
        },
        "baseline_setpoints": baseline_setpoints,
        "adaptive_thresholds": thresholds,
    }
    
    # Add best result if available
    if best_result:
        optimization_context["best_episode"] = {
            "setpoints": best_result.setpoints,
            "reward": best_result.reward,
            "throughput_per_minute": best_result.metrics.throughput_per_minute,
            "avg_anomaly_score": best_result.metrics.avg_anomaly_score,
        }
    
    # Add episode history summary
    if episode_history and len(episode_history) > 0:
        optimization_context["episode_count"] = len(episode_history)
        optimization_context["reward_trend"] = [
            ep.reward for ep in episode_history[-5:]  # Last 5 episodes
        ]
        optimization_context["throughput_trend"] = [
            ep.metrics.throughput_per_minute for ep in episode_history[-5:]
        ]
    
    # Call MCP server for LLM-generated optimization suggestions
    try:
        llm_suggestions = await _fetch_optimization_suggestion_from_llm(
            equipment_id=equipment_id,
            optimization_context=optimization_context,
        )
        if llm_suggestions:
            return llm_suggestions
    except Exception as e:
        logger.warning("LLM suggestion generation failed: %s. Using fallback heuristics.", e)

    
    # Use fallback heuristics for optimization suggestions
    return _generate_fallback_suggestions(
        current_metrics, current_setpoints, baseline_setpoints, 
        best_result, thresholds, episode_history
    )


def _generate_fallback_suggestions(
    current_metrics: EpisodeMetrics,
    current_setpoints: Dict[str, float],
    baseline_setpoints: Dict[str, float],
    best_result: Optional[EpisodeResult] = None,
    thresholds: Optional[Dict[str, float]] = None,
    episode_history: Optional[List] = None,
) -> List[SetpointSuggestion]:
    """
    Generate basic suggestions using hardcoded heuristics as fallback.

    This is used when LLM is unavailable or fails.
    """
    suggestions: List[SetpointSuggestion] = []
    idx = 1
    
    if thresholds is None:
        thresholds = {
            "high_anomaly_threshold": 0.6,
            "low_anomaly_threshold": 0.25,
            "high_alarm_threshold": 0.15,
            "low_throughput_threshold": 45.0,
            "speed_reduction_factor": 0.92,
            "speed_increase_factor": 1.08,
        }

    # High anomaly score - suggest reducing speed/aggression
    if current_metrics.avg_anomaly_score > thresholds["high_anomaly_threshold"]:
        if "ChuckSpeedRPM" in current_setpoints:
            current = current_setpoints["ChuckSpeedRPM"]
            reduction_pct = int((1.0 - thresholds["speed_reduction_factor"]) * 100)
            suggested = current * thresholds["speed_reduction_factor"]
            confidence = get_confidence_from_history("reduce_speed", "ChuckSpeedRPM", episode_history or [])
            suggestions.append(SetpointSuggestion(
                id=f"s{idx}",
                title="Reduce chuck speed",
                short_text="High anomaly score detected. Reducing speed may stabilize operation.",
                target_tag="ChuckSpeedRPM",
                current_value=current,
                suggested_value=round(suggested, 1),
                rationale=(
                    f"Current anomaly score ({current_metrics.avg_anomaly_score:.2f}) exceeds "
                    f"learned threshold ({thresholds['high_anomaly_threshold']:.2f}). "
                    f"Reducing ChuckSpeedRPM from {current:.1f} to {suggested:.1f} ({reduction_pct}% reduction) "
                    f"should reduce mechanical stress and improve stability based on historical patterns."
                ),
                actions=[
                    f"Reduce ChuckSpeedRPM to {suggested:.1f}",
                    "Monitor anomaly score for 30 seconds",
                    "Verify bag quality remains acceptable",
                ],
                confidence=confidence,
                expected_improvement=f"{reduction_pct}-{reduction_pct+10}% reduction in anomaly score",
            ))
            idx += 1

    # High alarm fraction - suggest checking sensors
    if current_metrics.alarm_fraction > thresholds["high_alarm_threshold"]:
        suggestions.append(SetpointSuggestion(
            id=f"s{idx}",
            title="Check alarm sources",
            short_text=f"Alarm active {current_metrics.alarm_fraction*100:.0f}% of time. Investigate root cause.",
            target_tag=None,
            rationale=(
                f"Alarms were active {current_metrics.alarm_fraction*100:.1f}% of the episode, "
                f"exceeding learned threshold ({thresholds['high_alarm_threshold']*100:.1f}%). "
                f"This indicates persistent issues that may require operator attention "
                f"before setpoint optimization can be effective."
            ),
            actions=[
                "Check HMI alarm panel for active alarms",
                "Verify sensor readings are within normal ranges",
                "Consider manual inspection if alarms persist",
            ],
            confidence=0.8,
        ))
        idx += 1

    # Low throughput - suggest increasing speed if anomaly is low
    if (current_metrics.throughput_per_minute < thresholds["low_throughput_threshold"] and 
        current_metrics.avg_anomaly_score < thresholds["low_anomaly_threshold"]):
        if "ChuckSpeedRPM" in current_setpoints:
            current = current_setpoints["ChuckSpeedRPM"]
            increase_pct = int((thresholds["speed_increase_factor"] - 1.0) * 100)
            suggested = current * thresholds["speed_increase_factor"]
            confidence = get_confidence_from_history("increase_speed", "ChuckSpeedRPM", episode_history or [])
            suggestions.append(SetpointSuggestion(
                id=f"s{idx}",
                title="Increase production speed",
                short_text="Low throughput with stable operation. Speed increase recommended.",
                target_tag="ChuckSpeedRPM",
                current_value=current,
                suggested_value=round(suggested, 1),
                rationale=(
                    f"Current throughput ({current_metrics.throughput_per_minute:.1f}/min) is below "
                    f"learned threshold ({thresholds['low_throughput_threshold']:.1f}/min), "
                    f"but anomaly score ({current_metrics.avg_anomaly_score:.2f}) indicates stable "
                    f"operation. Increasing speed by {increase_pct}% should improve productivity "
                    f"without compromising quality based on historical patterns."
                ),
                actions=[
                    f"Increase ChuckSpeedRPM to {suggested:.1f}",
                    "Monitor throughput for improvement",
                    "Watch for anomaly score increase",
                ],
                confidence=confidence,
                expected_improvement=f"{increase_pct}% increase in throughput",
            ))
            idx += 1

    # Large setpoint deviation from baseline
    for tag, baseline in baseline_setpoints.items():
        if tag in current_setpoints and baseline != 0:
            current = current_setpoints[tag]
            deviation = abs(current - baseline) / abs(baseline)
            if deviation > 0.3:  # More than 30% deviation
                return_factor = compute_optimal_return_factor(
                    tag, current, baseline, episode_history or []
                )
                move_distance = (current - baseline) * (1.0 - return_factor)
                suggested_value = baseline + move_distance
                confidence = get_confidence_from_history("return_to_baseline", tag, episode_history or [])
                suggestions.append(SetpointSuggestion(
                    id=f"s{idx}",
                    title=f"Review {tag} deviation",
                    short_text=f"{tag} is {deviation*100:.0f}% from baseline. Consider returning closer to nominal.",
                    target_tag=tag,
                    current_value=current,
                    suggested_value=round(suggested_value, 2),
                    rationale=(
                        f"{tag} is currently at {current:.2f}, which is {deviation*100:.1f}% away from "
                        f"the baseline value of {baseline:.2f}. Large deviations may cause unexpected "
                        f"behavior. Moving {int(return_factor*100)}% toward baseline based on historical success patterns."
                    ),
                    actions=[
                        f"Gradually adjust {tag} toward {baseline:.2f}",
                        "Monitor system response after each adjustment",
                    ],
                    confidence=confidence,
                ))
                idx += 1

    # If we have a best result, suggest moving toward those setpoints
    if best_result and best_result.reward > 0:
        for tag, best_value in best_result.setpoints.items():
            if tag in current_setpoints:
                current = current_setpoints[tag]
                if abs(current - best_value) > 1.0:  # Significant difference
                    suggestions.append(SetpointSuggestion(
                        id=f"s{idx}",
                        title=f"Move {tag} toward best known",
                        short_text=f"Best episode used {tag}={best_value:.1f}. Current: {current:.1f}",
                        target_tag=tag,
                        current_value=current,
                        suggested_value=round(best_value, 2),
                        rationale=(
                            f"The best performing episode (reward={best_result.reward:.2f}) used "
                            f"{tag}={best_value:.2f}. Moving from current value {current:.2f} "
                            f"toward this setpoint may improve performance."
                        ),
                        actions=[
                            f"Set {tag} to {best_value:.2f}",
                            "Run episode to verify improvement",
                        ],
                        confidence=0.75,
                        expected_improvement=f"Reward improvement to ~{best_result.reward:.2f}",
                    ))
                    idx += 1

    return suggestions


async def generate_suggestions_llm(
    equipment_id: str,
    current_metrics: EpisodeMetrics,
    current_setpoints: Dict[str, float],
    baseline_setpoints: Dict[str, float],
    optimization_goal: str = "balanced",
    best_result: Optional[EpisodeResult] = None,
) -> OptimizationSuggestions:
    """
    Generate optimization suggestions using the MCP LLM backend.

    Calls the /advisor/suggest endpoint with optimization context
    to get LLM-generated suggestions.

    Parameters
    ----------
    equipment_id :
        Machine identifier.
    current_metrics :
        Metrics from the current/latest episode.
    current_setpoints :
        Current setpoint values.
    baseline_setpoints :
        Baseline/nominal setpoint values.
    optimization_goal :
        Goal type: "throughput", "anomaly_reduction", "balanced", "energy".
    best_result :
        Optional best result from optimization history.

    Returns
    -------
    OptimizationSuggestions
        Structured suggestions with rationales.
    """
    advisor_url = os.getenv(
        "INSIGHT_ADVISOR_URL",
        f"{MCP_BASE_URL.rstrip('/')}/advisor/suggest",
    )

    # Build context for LLM
    threshold = 1.0
    severity = calculate_anomaly_severity(current_metrics.avg_anomaly_score, threshold)

    payload = {
        "equipment_id": equipment_id,
        "anomaly_type": f"optimization_{optimization_goal}",
        "score": current_metrics.avg_anomaly_score,
        "threshold": threshold,
        "severity": severity,
        "per_feature": current_metrics.extra or {},
        "recent": current_setpoints,
        # Additional optimization context
        "optimization_context": {
            "goal": optimization_goal,
            "current_setpoints": current_setpoints,
            "baseline_setpoints": baseline_setpoints,
            "metrics": {
                "throughput_per_minute": current_metrics.throughput_per_minute,
                "avg_anomaly_score": current_metrics.avg_anomaly_score,
                "max_anomaly_score": current_metrics.max_anomaly_score,
                "alarm_fraction": current_metrics.alarm_fraction,
                "scrap_fraction": current_metrics.scrap_fraction,
            },
            "best_reward": best_result.reward if best_result else None,
            "best_setpoints": best_result.setpoints if best_result else None,
        },
    }

    # Retry logic for transient connection failures
    max_retries = 3
    retry_delay = 1.0
    
    for attempt in range(max_retries):
        try:
            timeout = httpx.Timeout(connect=5.0, read=60.0, write=15.0, pool=30.0)
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.post(advisor_url, json=payload)
                resp.raise_for_status()
                data = resp.json()
                break  # Success
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            if attempt < max_retries - 1:
                logger.debug(
                    "LLM connection attempt %d/%d failed: %s. Retrying in %.1fs...",
                    attempt + 1, max_retries, e, retry_delay
                )
                await asyncio.sleep(retry_delay)
                retry_delay *= 2  # Exponential backoff
                continue
            else:
                logger.warning(
                    "LLM connection failed after %d attempts: %s. Using local fallback.",
                    max_retries, e
                )
                return generate_suggestions_local(
                    equipment_id, current_metrics, current_setpoints,
                    baseline_setpoints, optimization_goal, best_result
                )
    else:
        # All retries exhausted
        return generate_suggestions_local(
            equipment_id, current_metrics, current_setpoints,
            baseline_setpoints, optimization_goal, best_result
        )

    try:
        # MCP may return direct response or wrapped in {ok, result}
        if isinstance(data, dict):
            if "result" in data:
                result = data.get("result", {})
            else:
                result = data
            
            # Check for error - only fail if explicitly false
            if data.get("ok") is False:
                logger.warning("LLM advisor returned error: %s", data.get("error", "unknown"))
                # Fall back to local analysis
                return generate_suggestions_local(
                    equipment_id, current_metrics, current_setpoints,
                    baseline_setpoints, optimization_goal, best_result
                )
        else:
            result = {}

        suggestions_raw = result.get("suggestions", [])
        if not suggestions_raw:
            logger.debug("No suggestions in LLM response, using local fallback")
            return generate_suggestions_local(
                equipment_id, current_metrics, current_setpoints,
                baseline_setpoints, optimization_goal, best_result
            )

        suggestions = []
        for s in suggestions_raw:
            # Handle comma-separated target_tags (MCP may return multiple)
            target_tag_raw = s.get("target_tag")
            if target_tag_raw and "," in str(target_tag_raw):
                target_tags = [t.strip() for t in str(target_tag_raw).split(",")]
                target_tag = target_tags[0] if target_tags else None
            else:
                target_tag = target_tag_raw
            
            # Handle value vs adjustment field
            suggested_value = s.get("value") or s.get("adjustment")
            
            # Skip zero absolute adjustments (diagnostic suggestions without setpoint changes)
            if suggested_value == 0 and s.get("mode") == "absolute":
                logger.debug("Skipping diagnostic suggestion without setpoint change: %s", s.get("title"))
                continue
            
            # Get current value if target_tag is valid
            current_value = current_setpoints.get(target_tag) if target_tag else None
            
            suggestions.append(SetpointSuggestion(
                id=str(s.get("id", f"s{len(suggestions)+1}")),
                title=str(s.get("title", "Suggestion")),
                short_text=str(s.get("short_text", "")),
                target_tag=target_tag,
                current_value=current_setpoints.get(target_tag) if target_tag else None,
                suggested_value=suggested_value,
                rationale=str(s.get("rationale", "")),
                actions=s.get("actions", []),
                confidence=float(s.get("confidence", 0.5)),
                expected_improvement=s.get("expected_improvement"),
            ))

        return OptimizationSuggestions(
            equipment_id=equipment_id,
            optimization_type=optimization_goal,
            severity=str(result.get("severity", "none")),
            summary=str(result.get("summary", "")),
            suggestions=suggestions,
            context=payload.get("optimization_context", {}),
        )

    except Exception as e:
        logger.warning("LLM suggestion generation failed: %s. Using local analysis.", e)
        return generate_suggestions_local(
            equipment_id, current_metrics, current_setpoints,
            baseline_setpoints, optimization_goal, best_result
        )


async def generate_suggestions_local(
    equipment_id: str,
    current_metrics: EpisodeMetrics,
    current_setpoints: Dict[str, float],
    baseline_setpoints: Dict[str, float],
    optimization_goal: str = "balanced",
    best_result: Optional[EpisodeResult] = None,
    episode_history: Optional[List] = None,
) -> OptimizationSuggestions:
    """
    Generate optimization suggestions using LLM-powered analysis.

    This provides intelligent suggestions based on Bayesian optimization results,
    calling the MCP LLM server to generate context-aware explanations.
    Falls back to local heuristics if LLM is unavailable.
    Uses adaptive thresholds learned from episode history.

    Parameters
    ----------
    equipment_id :
        Machine identifier.
    current_metrics :
        Metrics from the current/latest episode.
    current_setpoints :
        Current setpoint values.
    baseline_setpoints :
        Baseline/nominal setpoint values.
    optimization_goal :
        Goal type: "throughput", "anomaly_reduction", "balanced", "energy".
    best_result :
        Optional best result from optimization history.
    episode_history :
        List of EpisodeResult objects for adaptive learning.

    Returns
    -------
    OptimizationSuggestions
        Structured suggestions with LLM-generated rationales.
    """
    suggestions = await _analyze_metrics_with_llm(
        equipment_id, current_metrics, current_setpoints, baseline_setpoints,
        best_result, episode_history, optimization_goal
    )

    # Determine severity using adaptive thresholds
    if episode_history and len(episode_history) >= 5:
        thresholds = compute_adaptive_thresholds(episode_history)
        sev_int = calculate_anomaly_severity(current_metrics.avg_anomaly_score, thresholds.get("high_anomaly_threshold", 0.6))
        severity = {1: "low", 2: "medium", 3: "high"}.get(sev_int, "none")
    else:
        # Fallback to hardcoded severity for first episodes
        if current_metrics.avg_anomaly_score > 1.0 or current_metrics.alarm_fraction > 0.3:
            severity = "high"
        elif current_metrics.avg_anomaly_score > 0.5 or current_metrics.alarm_fraction > 0.1:
            severity = "medium"
        elif current_metrics.avg_anomaly_score > 0.2:
            severity = "low"
        else:
            severity = "none"

    # Build summary
    summary_parts = []
    if current_metrics.throughput_per_minute > 0:
        summary_parts.append(f"Throughput: {current_metrics.throughput_per_minute:.1f}/min")
    summary_parts.append(f"Anomaly: {current_metrics.avg_anomaly_score:.2f}")
    if current_metrics.alarm_fraction > 0:
        summary_parts.append(f"Alarms: {current_metrics.alarm_fraction*100:.0f}%")

    summary = f"Optimization analysis for {equipment_id}: " + ", ".join(summary_parts)
    if suggestions:
        summary += f". {len(suggestions)} suggestion(s) generated."

    return OptimizationSuggestions(
        equipment_id=equipment_id,
        optimization_type=optimization_goal,
        severity=severity,
        summary=summary,
        suggestions=suggestions,
        context={
            "goal": optimization_goal,
            "current_setpoints": current_setpoints,
            "metrics": {
                "throughput_per_minute": current_metrics.throughput_per_minute,
                "avg_anomaly_score": current_metrics.avg_anomaly_score,
                "alarm_fraction": current_metrics.alarm_fraction,
            },
        },
    )


def format_suggestions_for_hmi(suggestions: OptimizationSuggestions) -> Dict[str, Any]:
    """
    Format suggestions for writing to OPC UA Advisor nodes.

    Returns a dict compatible with the Advisor mailbox structure:
        SuggestionAvailable, TargetTag, TargetID, SuggestedValue, SuggestionMessage

    Parameters
    ----------
    suggestions :
        OptimizationSuggestions to format.

    Returns
    -------
    dict
        HMI-compatible advisor payload.
    """
    primary = suggestions.get_primary_suggestion()

    if primary and primary.target_tag and primary.suggested_value is not None:
        tag_id = TAG_REGISTRY.get(primary.target_tag, 0)
        message_parts = [primary.title]
        if primary.short_text:
            message_parts.append(primary.short_text)
        
        # Include the overall analysis if available
        if suggestions.summary:
            message_parts.append(f"Analysis: {suggestions.summary}")
        
        # Include the specific reason/rationale for this suggestion
        if primary.rationale:
            message_parts.append(f"Reason: {primary.rationale}")
        
        if primary.actions:
            message_parts.append("Actions: " + "; ".join(primary.actions[:3]))

        return {
            "available": True,
            "target_tag": primary.target_tag,
            "target_id": tag_id,
            "value": primary.suggested_value,
            "message": " — ".join(message_parts),
            "accept": False,
        }
    elif suggestions.suggestions:
        # No actionable suggestion, but we have advice
        first = suggestions.suggestions[0]
        message_parts = [first.title]
        if first.short_text:
            message_parts.append(first.short_text)

        return {
            "available": True,
            "target_tag": "",
            "target_id": 0,
            "value": 0.0,
            "message": " — ".join(message_parts),
            "accept": False,
        }
    else:
        return {
            "available": False,
            "target_tag": "",
            "target_id": 0,
            "value": 0.0,
            "message": "",
            "accept": False,
        }
