"""
Adaptive suggestion heuristics that learn from episode history.

Instead of hardcoded thresholds (10% change, 0.5 anomaly threshold, etc.),
these functions derive suggestion parameters from observed episode patterns.
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional, Tuple

import numpy as np

from .models import EpisodeResult, EpisodeMetrics

logger = logging.getLogger("insight.optimization.adaptive_suggestions")


def compute_adaptive_thresholds(
    episode_history: List[EpisodeResult],
) -> Dict[str, float]:
    """
    Compute adaptive thresholds for suggestion heuristics from episode history.
    
    Parameters
    ----------
    episode_history :
        List of (setpoints, reward, metrics) tuples from past episodes
        
    Returns
    -------
    dict
        Adaptive threshold values:
        - high_anomaly_threshold: When to suggest anomaly reduction
        - low_anomaly_threshold: When system is stable enough for speed increase
        - high_alarm_threshold: When alarms are problematic
        - low_throughput_threshold: When throughput is suboptimal
        - speed_reduction_factor: How much to reduce speed (instead of 0.9)
        - speed_increase_factor: How much to increase speed (instead of 1.1)
    """
    if len(episode_history) < 5:
        # Not enough data - use conservative defaults
        return {
            "high_anomaly_threshold": 0.6,
            "low_anomaly_threshold": 0.25,
            "high_alarm_threshold": 0.15,
            "low_throughput_threshold": 45.0,
            "speed_reduction_factor": 0.92,  # 8% reduction
            "speed_increase_factor": 1.08,   # 8% increase
        }
    
    # Extract metrics from history
    anomaly_scores = [ep.metrics.avg_anomaly_score for ep in episode_history]
    alarm_fractions = [ep.metrics.alarm_fraction for ep in episode_history]
    throughputs = [ep.metrics.throughput_per_minute for ep in episode_history]
    rewards = [ep.reward for ep in episode_history]
    
    # Compute percentiles to define thresholds
    anomaly_p75 = float(np.percentile(anomaly_scores, 75))  # Top 25% anomalies
    anomaly_p25 = float(np.percentile(anomaly_scores, 25))  # Bottom 25% (good)
    alarm_p75 = float(np.percentile(alarm_fractions, 75))
    throughput_p25 = float(np.percentile(throughputs, 25))  # Bottom 25% (low)
    
    # Compute optimal adjustment factors by comparing top/bottom quartiles
    top_performers = sorted(episode_history, key=lambda ep: ep.reward, reverse=True)[:len(episode_history)//4]
    bottom_performers = sorted(episode_history, key=lambda ep: ep.reward)[:len(episode_history)//4]
    
    # Analyze speed differences between good and bad episodes
    speed_reduction_factor = 0.92  # Default
    speed_increase_factor = 1.08   # Default
    
    if "ChuckSpeedRPM" in episode_history[0].setpoints:
        top_speeds = [ep.setpoints["ChuckSpeedRPM"] for ep in top_performers if "ChuckSpeedRPM" in ep.setpoints]
        bottom_speeds = [ep.setpoints["ChuckSpeedRPM"] for ep in bottom_performers if "ChuckSpeedRPM" in ep.setpoints]
        
        if top_speeds and bottom_speeds:
            avg_top = np.mean(top_speeds)
            avg_bottom = np.mean(bottom_speeds)
            
            # If bad episodes had higher speeds, suggest more aggressive reduction
            if avg_bottom > avg_top:
                speed_diff_ratio = avg_top / avg_bottom
                speed_reduction_factor = max(0.85, min(0.95, speed_diff_ratio))
            
            # If good episodes had higher speeds, suggest more aggressive increase
            elif avg_top > avg_bottom:
                speed_diff_ratio = avg_top / avg_bottom
                speed_increase_factor = max(1.05, min(1.15, speed_diff_ratio))
    
    thresholds = {
        "high_anomaly_threshold": max(0.4, min(0.7, anomaly_p75)),
        "low_anomaly_threshold": max(0.15, min(0.35, anomaly_p25)),
        "high_alarm_threshold": max(0.08, min(0.2, alarm_p75)),
        "low_throughput_threshold": max(30.0, min(60.0, throughput_p25)),
        "speed_reduction_factor": round(speed_reduction_factor, 3),
        "speed_increase_factor": round(speed_increase_factor, 3),
    }
    
    logger.debug("Computed adaptive suggestion thresholds: %s", thresholds)
    return thresholds


def compute_optimal_return_factor(
    parameter_name: str,
    current_value: float,
    baseline_value: float,
    episode_history: List[EpisodeResult],
) -> float:
    """
    Compute optimal return factor for bringing a parameter back toward baseline.
    
    Instead of hardcoded 0.5 (halfway), analyzes episode history to find
    the return factor that historically led to best improvements.
    
    Parameters
    ----------
    parameter_name :
        Name of the parameter (e.g., "ChuckSpeedRPM")
    current_value :
        Current setpoint value
    baseline_value :
        Baseline/reference value
    episode_history :
        Past episode observations
        
    Returns
    -------
    float
        Factor between 0.0 (stay at current) and 1.0 (return fully to baseline)
    """
    if len(episode_history) < 10:
        return 0.6  # Conservative default - move 60% toward baseline
    
    # Find episodes where this parameter moved toward baseline
    improvements = []
    
    for i in range(1, len(episode_history)):
        prev_ep = episode_history[i-1]
        curr_ep = episode_history[i]
        
        if parameter_name not in prev_ep.setpoints or parameter_name not in curr_ep.setpoints:
            continue
        
        prev_val = prev_ep.setpoints[parameter_name]
        curr_val = curr_ep.setpoints[parameter_name]
        prev_reward = prev_ep.reward
        curr_reward = curr_ep.reward
        
        # Check if moved toward baseline and reward improved
        prev_distance = abs(prev_val - baseline_value)
        curr_distance = abs(curr_val - baseline_value)
        
        if curr_distance < prev_distance and prev_distance > 0:
            # Moved toward baseline
            return_factor = (prev_distance - curr_distance) / prev_distance
            reward_change = curr_reward - prev_reward
            improvements.append((return_factor, reward_change))
    
    if not improvements:
        return 0.6  # No data
    
    # Find the return factor that led to best improvements
    # Weight by reward improvement
    weighted_factors = []
    for factor, reward_delta in improvements:
        if reward_delta > 0:  # Only consider improvements
            weighted_factors.append(factor)
    
    if weighted_factors:
        optimal_factor = float(np.median(weighted_factors))
        return max(0.3, min(0.9, optimal_factor))  # Clamp to reasonable range
    
    return 0.6


def infer_severity_from_metrics(
    metrics: EpisodeMetrics,
    thresholds: Dict[str, float],
) -> str:
    """
    Infer suggestion severity level from metrics using adaptive thresholds.
    
    Parameters
    ----------
    metrics :
        Current episode metrics
    thresholds :
        Adaptive thresholds from compute_adaptive_thresholds()
        
    Returns
    -------
    str
        Severity: "none", "low", "medium", "high"
    """
    severity_score = 0
    
    # Check anomaly score
    if metrics.avg_anomaly_score > thresholds["high_anomaly_threshold"]:
        severity_score += 2
    elif metrics.avg_anomaly_score > thresholds["low_anomaly_threshold"]:
        severity_score += 1
    
    # Check alarm fraction
    if metrics.alarm_fraction > thresholds["high_alarm_threshold"]:
        severity_score += 2
    elif metrics.alarm_fraction > thresholds["high_alarm_threshold"] * 0.5:
        severity_score += 1
    
    # Check throughput
    if metrics.throughput_per_minute < thresholds["low_throughput_threshold"]:
        severity_score += 1
    
    # Check scrap
    if metrics.scrap_fraction > 0.1:
        severity_score += 2
    elif metrics.scrap_fraction > 0.05:
        severity_score += 1
    
    if severity_score >= 4:
        return "high"
    elif severity_score >= 2:
        return "medium"
    elif severity_score >= 1:
        return "low"
    else:
        return "none"


def get_confidence_from_history(
    suggestion_type: str,
    parameter_name: Optional[str],
    episode_history: List[EpisodeResult],
) -> float:
    """
    Compute confidence level for a suggestion based on historical success rate.
    
    Parameters
    ----------
    suggestion_type :
        Type of suggestion: "reduce_speed", "increase_speed", "return_to_baseline", etc.
    parameter_name :
        Target parameter name (if applicable)
    episode_history :
        Past episodes
        
    Returns
    -------
    float
        Confidence between 0.0 and 1.0
    """
    if len(episode_history) < 5:
        return 0.5  # Low confidence without history
    
    # Analyze similar past changes
    successful_changes = 0
    total_changes = 0
    
    for i in range(1, len(episode_history)):
        prev_ep = episode_history[i-1]
        curr_ep = episode_history[i]
        
        if not parameter_name or parameter_name not in prev_ep.setpoints or parameter_name not in curr_ep.setpoints:
            continue
        
        prev_val = prev_ep.setpoints[parameter_name]
        curr_val = curr_ep.setpoints[parameter_name]
        prev_reward = prev_ep.reward
        curr_reward = curr_ep.reward
        change_ratio = curr_val / prev_val if prev_val != 0 else 1.0
        
        # Check if change matches suggestion type
        is_matching_type = False
        
        if suggestion_type == "reduce_speed" and change_ratio < 0.98:
            is_matching_type = True
        elif suggestion_type == "increase_speed" and change_ratio > 1.02:
            is_matching_type = True
        elif suggestion_type == "return_to_baseline":
            # Check if moved toward baseline (hard to define, skip for now)
            continue
        
        if is_matching_type:
            total_changes += 1
            # Consider successful if reward improved AND relevant metric improved
            reward_improved = curr_reward > prev_reward
            
            if suggestion_type == "reduce_speed":
                metric_improved = curr_ep.metrics.avg_anomaly_score < prev_ep.metrics.avg_anomaly_score
            elif suggestion_type == "increase_speed":
                metric_improved = curr_ep.metrics.throughput_per_minute > prev_ep.metrics.throughput_per_minute
            else:
                metric_improved = True
            
            if reward_improved and metric_improved:
                successful_changes += 1
    
    if total_changes >= 3:
        success_rate = successful_changes / total_changes
        # Convert to confidence with some uncertainty
        confidence = 0.3 + (success_rate * 0.6)  # Range: 0.3 to 0.9
        return round(confidence, 2)
    
    return 0.6  # Moderate default confidence
