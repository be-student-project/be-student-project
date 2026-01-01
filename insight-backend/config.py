from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Tuple, List, Dict

"""
Runtime configuration/helper for the Insight backend.

Model feature set is defined in FEATURES and matches simulator CSV columns
and OPC UA tag names.
"""


FEATURES: List[str] = [
    "MachineRunning",
    "AxisMaster",
    "BagCount",
    "Web1",
    "Web2",
    "DiffBetwLanes",
    "AxisInfeedNip",
    "AxisSeparationNip",
    "AxisWindingBelt",
    "OnRollPosMM",
    "OnRollPosMMs",
    "ChuckSpeedRPM",
    "ChuckSpeedMMs",
    "MissingRegMarks",
    "IonizationStatus",
    "AlarmsActive",
    "AlarmsUnacknowledged",
]


SCENARIO_FEATURE_MAP = {
    "lane_drift_suspected": ["DiffBetwLanes", "Web1", "Web2", "AxisInfeedNip"],
    "registration_issue_suspected": ["MissingRegMarks"],
    "sensor_stuck_suspected": ["Web1", "Web2"],
    "ion_fault_suspected": ["IonizationStatus"],
    "winder_slip_suspected": ["OnRollPosMMs", "ChuckSpeedMMs"],
}


@dataclass
class ModelConfig:
    """
    LSTM autoencoder model configuration bound to FEATURES.
    """
    features: Tuple[str, ...] = tuple(FEATURES)
    seq_len: int = 60
    hidden: int = 64
    latent: int = 32
    layers: int = 1
    dropout: float = 0.0


@dataclass
class Paths:
    """
    Filesystem locations for models and artifacts.
    """
    root: Path = Path(__file__).parent
    models: Path = root / "models"
    artifacts: Path = root / "artifacts"


PATHS = Paths()
PATHS.models.mkdir(exist_ok=True, parents=True)
PATHS.artifacts.mkdir(exist_ok=True, parents=True)


def _env(key: str, default: str) -> str:
    """
    Fetch an environment variable with a safe default.
    """
    v = os.getenv(key)
    return default if v is None or v == "" else v


def _get_equipment_list() -> List[str]:
    """
    Determine equipment list from NAME/COUNT variables.
    Defaults to Machine1, Machine2, Machine3 if unset.
    """
    name = os.getenv("OPCUA_EQUIPMENT_NAME", "Machine")
    try:
        count = int(os.getenv("OPCUA_EQUIPMENT_COUNT", "3"))
    except ValueError:
        count = 3

    return [f"{name}{i}" for i in range(1, count + 1)]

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
    if ratio < ANOMALY_SCORE_MARGIN:
        return 1
    elif ratio < ANOMALY_SCORE_MARGIN + .45:
        return 2
    else:
        return 3

def get_dominant_feature(per_feature: Dict[str, float]) -> str:
    """
    Select the feature with the largest reconstruction error as a single
    "affected tag" indicator for the Anomalies node.
    """
    if not per_feature:
        return ""
    return max(per_feature.items(), key=lambda kv: abs(float(kv[1])))[0]

def format_anomaly_description(anomaly_type: str, score: float, threshold: float) -> str:
    ratio = score / threshold if threshold > 0 else 0.0
    return (
        f"Model detected {anomaly_type.replace('_', ' ')} "
        f"(score={score:.3f}, threshold={threshold:.3f}, ratio={ratio:.2f})."
    )

def guess_anomaly_type(per_feature: Dict[str, float]) -> str:
    """
    Infer a coarse anomaly type label from per-feature reconstruction
    error values.
    """
    if not per_feature:
        return "data_anomaly"

    best_label = "data_anomaly"
    best_score = -1.0

    for label, keys in SCENARIO_FEATURE_MAP.items():
        total = sum(float(per_feature.get(k, 0.0)) for k in keys)
        if total > best_score:
            best_score = total
            best_label = label
    return best_label


OPCUA_ENDPOINT: str = _env("OPCUA_ENDPOINT", "opc.tcp://opc-sim:4840/freeopcua/server/")
OPCUA_NS_INDEX: int = int(_env("OPCUA_NS_INDEX", "2"))
OPCUA_EQUIPMENT: List[str] = _get_equipment_list()
OPCUA_POLL_INTERVAL: float = float(_env("OPCUA_POLL_INTERVAL", "1.0"))
OPCUA_FEATURE_MAP = json.loads(os.getenv("OPCUA_FEATURE_MAP", "{}"))

EXPLAIN_PROVIDER: str = _env("EXPLAIN_PROVIDER", "mcp")

MCP_BASE_URL: str = _env("MCP_BASE_URL", "http://mcp:8090")
MCP_MODEL: str = _env("MCP_MODEL", "/models/Qwen3-8B-Q4_K_M.gguf")

ANOMALY_TRIGGER_CONSEC = int(os.getenv("INSIGHT_ADVISOR_K", "4"))
ANOMALY_CLEAR_CONSEC = int(os.getenv("INSIGHT_ADVISOR_L", "6"))
ANOMALY_SCORE_MARGIN = float(os.getenv("INSIGHT_ADVISOR_SCORE_MARGIN", "1.05"))

DB_CONFIG = {
    "host": _env("DB_HOST", "db"),
    "port": int(_env("DB_PORT", "3306")),
    "user": _env("DB_USER", "user"),
    "passwd": _env("DB_PSW", "password"),
    "db": _env("DB_NAME", "insight"),
}

