from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import List, Tuple


"""
Runtime configuration for the Insight backend.

Includes model feature metadata, artifact paths, and environment-driven
settings for OPC UA and MCP connectivity. Defaults are container-friendly
and can be overridden via environment variables.
"""


def _env(key: str, default: str) -> str:
    """
    Fetch an environment variable with a safe default.
    """
    v = os.getenv(key)
    return default if v is None or v == "" else v


def _csv_list(s: str) -> List[str]:
    """
    Split a comma-separated string into a trimmed list.
    """
    return [p.strip() for p in s.split(",") if p.strip()]


_DEFAULT_FEATURES: List[str] = [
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


FEATURES: List[str] = _csv_list(
    _env("MODEL_FEATURES", ",".join(_DEFAULT_FEATURES))
)


@dataclass
class ModelConfig:
    """
    LSTM autoencoder model configuration bound to the current feature space.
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
    models: Path = Path(__file__).parent / "models"
    artifacts: Path = Path(__file__).parent / "artifacts"


PATHS = Paths()
PATHS.models.mkdir(exist_ok=True, parents=True)
PATHS.artifacts.mkdir(exist_ok=True, parents=True)


OPCUA_ENDPOINT: str = _env("OPCUA_ENDPOINT", "opc.tcp://opc-sim:4840/freeopcua/server/")
OPCUA_NS_INDEX: int = int(_env("OPCUA_NS_INDEX", "2"))
OPCUA_EQUIPMENT: List[str] = _csv_list(_env("OPCUA_EQUIPMENT", "Machine1,Machine2,Machine3"))
OPCUA_POLL_INTERVAL: float = float(_env("OPCUA_POLL_INTERVAL", "1.0"))
OPCUA_FEATURE_MAP = json.loads(os.getenv("OPCUA_FEATURE_MAP", "{}"))

EXPLAIN_PROVIDER: str = _env("EXPLAIN_PROVIDER", "mcp")

MCP_BASE_URL: str = _env("MCP_BASE_URL", "http://mcp:8090")
MCP_MODEL: str = _env("MCP_MODEL", "/models/Qwen3-8B-Q4_K_M.gguf")
