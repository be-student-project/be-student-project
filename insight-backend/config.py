from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Tuple, List


"""
Runtime configuration for the Insight backend.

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


OPCUA_ENDPOINT: str = _env("OPCUA_ENDPOINT", "opc.tcp://opc-sim:4840/freeopcua/server/")
OPCUA_NS_INDEX: int = int(_env("OPCUA_NS_INDEX", "2"))
OPCUA_EQUIPMENT: List[str] = _get_equipment_list()
OPCUA_POLL_INTERVAL: float = float(_env("OPCUA_POLL_INTERVAL", "1.0"))
OPCUA_FEATURE_MAP = json.loads(os.getenv("OPCUA_FEATURE_MAP", "{}"))

EXPLAIN_PROVIDER: str = _env("EXPLAIN_PROVIDER", "mcp")

MCP_BASE_URL: str = _env("MCP_BASE_URL", "http://mcp:8090")
MCP_MODEL: str = _env("MCP_MODEL", "/models/Qwen3-8B-Q4_K_M.gguf")


DB_CONFIG = {
    "host": _env("DB_HOST", "db"),
    "port": int(_env("DB_PORT", "3306")),
    "user": _env("DB_USER", "user"),
    "passwd": _env("DB_PSW", "password"),
    "db": _env("DB_NAME", "insight"),
}

