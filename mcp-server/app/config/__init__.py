"""
Configuration modules for MCP server performance and LLM settings.
"""

import os
from typing import Any, Dict

from .perf_profiles import PerfProfile, cpu_only, gpu_accel
from .load_perf import load_performance_profile


def _env_str(key: str, default: str) -> str:
    """Read string from environment with default fallback."""
    val = os.getenv(key)
    return default if val is None or val == "" else val


def _env_int(key: str, default: int) -> int:
    """Read integer from environment with default fallback."""
    try:
        return int(_env_str(key, str(default)))
    except Exception:
        return default


def _env_bool(key: str, default: bool) -> bool:
    """Read boolean from environment."""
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

    This function now delegates to the unified performance profile system
    while maintaining backward compatibility with the existing API.

    Keys:
      provider: Provider kind, defaults to 'llamacpp'.
      model_path: Filesystem path to a GGUF model.
      chat_format: Optional chat template name.
      n_ctx: Context window size.
      n_gpu_layers: Number of GPU layers to offload.
      n_threads: Optional CPU thread count.
      n_batch: Batch size for prompt processing.
      n_ubatch: Micro-batch size.
      base_url: Optional URL reserved for a future HTTP provider; None by default.
    """

    from .load_perf import load_performance_profile

    provider = _env_str("PROVIDER", "llamacpp")
    profile = load_performance_profile()

    return {
        "provider": provider,
        "model_path": profile.model_path,
        "chat_format": profile.chat_format,
        "n_ctx": profile.n_ctx,
        "n_gpu_layers": profile.n_gpu_layers,
        "n_threads": profile.n_threads,
        "n_batch": profile.n_batch,
        "n_ubatch": profile.n_ubatch,
        "use_mlock": profile.use_mlock,
        "use_mmap": profile.use_mmap,
        "f16_kv": profile.f16_kv,
        "flash_attn": profile.flash_attn,
        "numa": profile.numa,
        "rope_freq_scale": profile.rope_freq_scale,
        "rope_freq_base": profile.rope_freq_base,
        "low_vram": profile.low_vram_mode,
        "base_url": None,
    }


__all__ = [
    "PerfProfile",
    "cpu_only",
    "gpu_accel",
    "load_performance_profile",
    "hw_profile",
    "app_bind",
    "db_url",
    "data_source",
    "select_provider",
]
