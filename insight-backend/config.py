from dataclasses import dataclass
from pathlib import Path

# Core features (keep consistent across synth, training, inference, API)
FEATURES = ["Temperature","Pressure","Torque","Humidity","Voltage","Watts"]

@dataclass
class ModelConfig:
    features: list[str] = tuple(FEATURES)
    seq_len: int = 60          # timesteps per window
    hidden: int = 64           # LSTM hidden size
    latent: int = 32           # decoder init bottleneck
    layers: int = 1
    dropout: float = 0.0

@dataclass
class Paths:
    root: Path = Path(__file__).parent
    models: Path = Path(__file__).parent / "models"
    artifacts: Path = Path(__file__).parent / "artifacts"

PATHS = Paths()
PATHS.models.mkdir(exist_ok=True, parents=True)
PATHS.artifacts.mkdir(exist_ok=True, parents=True)

import os

# ---- OPC UA (simulator) ----
OPCUA_ENDPOINT = os.getenv("OPCUA_ENDPOINT", "opc.tcp://127.0.0.1:4840/freeopcua/server/")
OPCUA_NS_INDEX = int(os.getenv("OPCUA_NS_INDEX", "2"))
OPCUA_EQUIPMENT = os.getenv("OPCUA_EQUIPMENT", "Equipment_1,Equipment_2,Equipment_3").split(",")
OPCUA_POLL_INTERVAL = float(os.getenv("OPCUA_POLL_INTERVAL", "1.0"))

# ---- Explanation provider ----
EXPLAIN_PROVIDER = os.getenv("EXPLAIN_PROVIDER", "mcp")  # "mcp" or "template"

# ---- Model (MCP proxy) ----
MCP_BASE_URL = os.getenv("MCP_BASE_URL", "http://127.0.0.1:8080")
MCP_MODEL = os.getenv("MCP_MODEL", "/models/Qwen3-8B-Q4_K_M.gguf")  # not strictly needed for MCP proxy, but included for completeness
