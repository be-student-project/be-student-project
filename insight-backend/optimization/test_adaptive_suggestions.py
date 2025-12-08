"""
Test adaptive suggestion thresholds.

Verifies that suggestion heuristics learn from episode history instead of
using hardcoded values (10% reduction, 0.5 anomaly threshold, etc.).
"""

import sys
from pathlib import Path

# Direct imports from the module file
import importlib.util
spec = importlib.util.spec_from_file_location(
    "adaptive_suggestions",
    Path(__file__).parent / "adaptive_suggestions.py"
)
adaptive_suggestions = importlib.util.module_from_spec(spec)
sys.modules["adaptive_suggestions"] = adaptive_suggestions

# Need numpy
import numpy as np
sys.modules["numpy"] = np

# Mock the models module
from dataclasses import dataclass
from typing import Dict, List, Tuple

@dataclass
class EpisodeResult:
    setpoints: Dict[str, float]
    reward: float
    metrics: "EpisodeMetrics"

# Mock EpisodeMetrics for testing
@dataclass
class EpisodeMetrics:
    throughput_per_minute: float
    avg_anomaly_score: float
    max_anomaly_score: float
    alarm_fraction: float
    scrap_fraction: float = 0.0
    setpoint_change: float = 0.0


def test_adaptive_thresholds():
    """Test that thresholds adapt to episode history percentiles."""
    print("\n=== Test 1: Adaptive Thresholds ===")
    
    from optimization.adaptive_suggestions import compute_adaptive_thresholds
    
    # Create episode history with high anomalies (median ~0.7)
    episode_history = [
        (
            {"ChuckSpeedRPM": 100.0 + i},
            0.5 + i * 0.01,
            EpisodeMetrics(
                throughput_per_minute=50.0,
                avg_anomaly_score=0.6 + i * 0.02,
                max_anomaly_score=0.9,
                alarm_fraction=0.05,
            )
        )
        for i in range(20)
    ]
    
    thresholds = compute_adaptive_thresholds(episode_history)
    
    print(f"✓ High anomaly threshold: {thresholds['high_anomaly_threshold']:.2f}")
    print(f"✓ Low anomaly threshold: {thresholds['low_anomaly_threshold']:.2f}")
    print(f"✓ High alarm threshold: {thresholds['high_alarm_threshold']:.2f}")
    print(f"✓ Low throughput threshold: {thresholds['low_throughput_threshold']:.1f}")
    print(f"✓ Speed reduction factor: {thresholds['speed_reduction_factor']:.3f}")
    print(f"✓ Speed increase factor: {thresholds['speed_increase_factor']:.3f}")
    
    # Verify thresholds are adaptive (not default 0.6/0.25)
    assert thresholds['high_anomaly_threshold'] != 0.6, "Should adapt from default"
    assert 0.4 <= thresholds['high_anomaly_threshold'] <= 0.9, "Should be in reasonable range"
    
    print("✅ Adaptive thresholds computed correctly!\n")


def test_speed_adjustment_learning():
    """Test that speed adjustment factors learn from successful episodes."""
    print("=== Test 2: Speed Adjustment Learning ===")
    
    from optimization.adaptive_suggestions import compute_adaptive_thresholds
    
    # Create history where slower speeds performed better
    episode_history = []
    for i in range(30):
        speed = 140.0 - i * 2  # Decreasing speed
        reward = 0.3 + i * 0.02  # Increasing reward (better with lower speed)
        episode_history.append((
            {"ChuckSpeedRPM": speed},
            reward,
            EpisodeMetrics(
                throughput_per_minute=45.0,
                avg_anomaly_score=0.8 - i * 0.02,  # Lower anomaly with lower speed
                max_anomaly_score=0.95,
                alarm_fraction=0.1,
            )
        ))
    
    thresholds = compute_adaptive_thresholds(episode_history)
    
    print(f"✓ Top performers had lower speeds")
    print(f"✓ Learned speed reduction factor: {thresholds['speed_reduction_factor']:.3f}")
    
    # Should suggest more aggressive reduction since slow = good
    assert thresholds['speed_reduction_factor'] < 0.92, f"Should be more aggressive than default 0.92, got {thresholds['speed_reduction_factor']}"
    
    print("✅ Speed adjustment learning works!\n")


def test_return_factor_learning():
    """Test that baseline return factor learns from history."""
    print("=== Test 3: Baseline Return Factor Learning ===")
    
    from optimization.adaptive_suggestions import compute_optimal_return_factor
    
    # Create history showing gradual returns work best
    episode_history = []
    baseline = 100.0
    
    # Episode 1-5: Far from baseline, gradual improvements
    for i in range(5):
        current = 150.0 - i * 8  # Moving toward baseline gradually
        reward = 0.3 + i * 0.1  # Improving
        episode_history.append((
            {"ChuckSpeedRPM": current},
            reward,
            EpisodeMetrics(50.0, 0.5, 0.9, 0.05)
        ))
    
    return_factor = compute_optimal_return_factor(
        "ChuckSpeedRPM", 130.0, baseline, episode_history
    )
    
    print(f"✓ Baseline: {baseline}")
    print(f"✓ Current: 130.0")
    print(f"✓ Learned return factor: {return_factor:.2f}")
    print(f"✓ Suggested value: {baseline + (130.0 - baseline) * (1.0 - return_factor):.1f}")
    
    # Should learn a moderate return (not extreme 0.0 or 1.0)
    assert 0.3 <= return_factor <= 0.9, f"Return factor should be moderate, got {return_factor}"
    
    print("✅ Return factor learning works!\n")


def test_confidence_from_history():
    """Test that confidence increases with successful pattern history."""
    print("=== Test 4: Confidence Learning ===")
    
    from optimization.adaptive_suggestions import get_confidence_from_history
    
    # Create history with successful speed reductions
    episode_history = []
    for i in range(15):
        if i % 2 == 0:
            # Even: reduce speed → reward improves, anomaly drops
            episode_history.append((
                {"ChuckSpeedRPM": 110.0},
                0.6,
                EpisodeMetrics(48.0, 0.65, 0.9, 0.08)
            ))
            episode_history.append((
                {"ChuckSpeedRPM": 105.0},  # Reduced
                0.7,  # Better reward
                EpisodeMetrics(47.0, 0.55, 0.85, 0.06)  # Lower anomaly
            ))
    
    confidence = get_confidence_from_history("reduce_speed", "ChuckSpeedRPM", episode_history)
    
    print(f"✓ Confidence for 'reduce_speed': {confidence:.2f}")
    
    # Should have high confidence since reductions consistently worked
    assert confidence > 0.6, f"Confidence should be high with successful history, got {confidence}"
    
    print("✅ Confidence learning works!\n")


def test_severity_inference():
    """Test that severity is inferred from adaptive thresholds."""
    print("=== Test 5: Severity Inference ===")
    
    from optimization.adaptive_suggestions import compute_adaptive_thresholds, infer_severity_from_metrics
    
    # Create history
    episode_history = [
        (
            {"ChuckSpeedRPM": 100.0 + i},
            0.5,
            EpisodeMetrics(50.0, 0.3 + i * 0.01, 0.8, 0.05)
        )
        for i in range(20)
    ]
    
    thresholds = compute_adaptive_thresholds(episode_history)
    
    # Test different severity levels
    low_severity_metrics = EpisodeMetrics(55.0, 0.2, 0.5, 0.02)
    medium_severity_metrics = EpisodeMetrics(48.0, 0.45, 0.75, 0.08)
    high_severity_metrics = EpisodeMetrics(35.0, 0.75, 0.95, 0.18, scrap_fraction=0.12)
    
    low_sev = infer_severity_from_metrics(low_severity_metrics, thresholds)
    med_sev = infer_severity_from_metrics(medium_severity_metrics, thresholds)
    high_sev = infer_severity_from_metrics(high_severity_metrics, thresholds)
    
    print(f"✓ Low severity metrics → '{low_sev}'")
    print(f"✓ Medium severity metrics → '{med_sev}'")
    print(f"✓ High severity metrics → '{high_sev}'")
    
    assert low_sev in ["none", "low"], f"Expected low severity, got {low_sev}"
    assert med_sev in ["low", "medium"], f"Expected medium severity, got {med_sev}"
    assert high_sev in ["medium", "high"], f"Expected high severity, got {high_sev}"
    
    print("✅ Severity inference works!\n")


if __name__ == "__main__":
    print("Testing adaptive suggestion system (no hardcoded thresholds)...\n")
    
    test_adaptive_thresholds()
    test_speed_adjustment_learning()
    test_return_factor_learning()
    test_confidence_from_history()
    test_severity_inference()
    
    print("=" * 60)
    print("✅ ALL ADAPTIVE SUGGESTION TESTS PASSED!")
    print("=" * 60)
    print("\n📊 Summary:")
    print("  • Thresholds adapt from episode percentiles (not hardcoded)")
    print("  • Speed adjustments learn from successful patterns")
    print("  • Return factors optimize based on historical improvements")
    print("  • Confidence increases with consistent success")
    print("  • Severity inferred from learned thresholds")
    print("\nNo more 10% hardcoded magic numbers! 🎉")
