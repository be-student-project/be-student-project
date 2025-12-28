"""Shared severity calculation used by advisor and optimization modules.

Keep this as the canonical source of truth for anomaly severity.
"""

from __future__ import annotations


def calculate_anomaly_severity(score: float, threshold: float) -> int:
    """
    Calculate anomaly severity based on score/threshold ratio.

    Returns integer severity level:
    - 1: Low severity (ratio < 1.05)
    - 2: Medium severity (1.05 <= ratio < 1.5)
    - 3: High severity (ratio >= 1.5)

    This function is the canonical implementation and should be imported by
    consumers that need consistent severity values.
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
