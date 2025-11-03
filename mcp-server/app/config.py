"""
Configuration helpers for the MCP server.

This module provides defensive environment parsing for application bind settings,
database URL, data source selection, and provider configuration suitable for an
in-process llama.cpp backend.
"""

import os
from typing import Any, Dict, Optional


def _env_str(key: str, default: str) -> str:
    val = os.getenv(key)
    return default if val is None or val == "" else val


def _env_int(key: str, default: int) -> int:
    try:
        return int(_env_str(key, str(default)))
    except Exception:
        return default


def _env_bool(key: str, default: bool) -> bool:
    raw = _env_str(key, "true" if default else "false").strip().lower()
    return raw in {"1", "true", "yes", "y", "on"}


def hw_profile() -> str:
    """
    Return a coarse hardware profile string of either 'gpu' or 'cpu'.
    """
    cuda = os.getenv("CUDA_VISIBLE_DEVICES")
    return "gpu" if cuda not in (None, "", "-1") else "cpu"


def app_bind() -> Dict[str, Any]:
    """
    Return host and port for the FastAPI server.
    """
    return {
        "host": _env_str("MCP_HOST", "0.0.0.0"),
        "port": _env_int("MCP_PORT", 8090),
    }


def db_url() -> str:
    """
    Return the database URL if provided, otherwise an empty string.
    Building full URLs from split parts is handled in database_manager.
    """
    return os.getenv("DB_URL", "")


def data_source() -> Dict[str, str]:
    """
    Return data source selection and file path for file mode.
    """
    return {
        "data_source": _env_str("DATA_SOURCE", "sql").strip().lower(),
        "mock_file": _env_str("MOCK_FILE", "/app/mock/mock_data.json"),
    }


def select_provider() -> Dict[str, Any]:
    """
    Return provider configuration for the in-process llama.cpp backend.

    Keys:
      provider: Provider kind, defaults to 'llamacpp'.
      model_path: Filesystem path to a GGUF model. Falls back to MODEL if set.
      chat_format: Optional chat template name.
      n_ctx: Context window size.
      n_gpu_layers: Number of GPU layers to offload.
      n_threads: Optional CPU thread count.
      base_url: Optional URL reserved for a future HTTP provider; None by default.
    """
    provider = _env_str("PROVIDER", "llamacpp")
    model_path = os.getenv("MODEL_PATH") or os.getenv("MODEL") or "models/Qwen3-8B-Q4_K_M.gguf"
    chat_format = os.getenv("LLAMACPP_CHAT_FORMAT")
    n_ctx = _env_int("LLAMACPP_N_CTX", 4096)
    n_gpu_layers = _env_int("LLAMACPP_N_GPU_LAYERS", 0)
    n_threads_raw = os.getenv("LLAMACPP_N_THREADS")
    n_threads: Optional[int] = int(n_threads_raw) if n_threads_raw and n_threads_raw.isdigit() else None
    base_url = None
    return {
        "provider": provider,
        "model_path": model_path,
        "chat_format": chat_format,
        "n_ctx": n_ctx,
        "n_gpu_layers": n_gpu_layers,
        "n_threads": n_threads,
        "base_url": base_url,
    }
