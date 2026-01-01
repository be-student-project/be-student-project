"""
Runtime performance profile loader with automatic GPU detection.

This module provides a single function to load performance settings from:
1. Environment variable overrides (highest priority)
2. Explicit PROFILE selection (cpu_only or gpu_accel)
3. Auto-detection of GPU capabilities (fallback)

All llama.cpp configuration should be sourced through this module to maintain
a single source of truth for inference settings.
"""

from __future__ import annotations

import logging
import os
import subprocess
from typing import Optional

from .perf_profiles import PerfProfile, cpu_only, gpu_accel

log = logging.getLogger("config.load_perf")


def _env_str(key: str, default: Optional[str] = None) -> Optional[str]:
    """Read string from environment, returning None if empty."""
    val = os.getenv(key)
    if val is None or val == "":
        return default
    return val


def _env_int(key: str, default: Optional[int] = None) -> Optional[int]:
    """Read int from environment, returning default on error."""
    val = _env_str(key)
    if val is None:
        return default
    try:
        return int(val)
    except ValueError:
        log.warning(f"Invalid integer for {key}={val}, using default={default}")
        return default


def _env_float(key: str, default: Optional[float] = None) -> Optional[float]:
    """Read float from environment, returning default on error."""
    val = _env_str(key)
    if val is None:
        return default
    try:
        return float(val)
    except ValueError:
        log.warning(f"Invalid float for {key}={val}, using default={default}")
        return default


def _env_bool(key: str, default: bool = False) -> bool:
    """Read boolean from environment."""
    val = _env_str(key)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "y", "on"}


def _detect_gpu() -> bool:
    """
    Attempt to detect a usable GPU for llama-cpp-python.

    Detection Methods (in order):
    1. Check `CUDA_VISIBLE_DEVICES` env var (returns False if set to -1).
    2. Check for NVIDIA device files in `/dev` (container passthrough).
    3. Check for AMD DRI devices in `/dev/dri`.
    4. Check `llama_cpp.llama_supports_gpu_offload()` availability.
    5. Run `nvidia-smi` (if installed).
    6. Run `rocm-smi` (if installed).

    Returns:
        bool: True if a GPU is detected and accessible, False otherwise.
    """
    cuda_devices = os.getenv("CUDA_VISIBLE_DEVICES", "").strip()
    if cuda_devices == "-1":
        log.info("CUDA_VISIBLE_DEVICES=-1, GPU detection explicitly disabled")
        return False

    # 1. NVIDIA Device Files
    try:
        if os.path.exists("/dev"):
            nvidia_devices = [f for f in os.listdir("/dev") if f.startswith("nvidia")]
            if nvidia_devices:
                log.info(f"Detected NVIDIA GPU device files: {nvidia_devices}")
                try:
                    if os.path.exists("/dev/nvidia0"):
                        with open("/dev/nvidia0", "rb") as f:
                            pass
                        log.info("Confirmed GPU device access")
                        return True
                except (PermissionError, OSError) as e:
                    log.warning(f"GPU devices exist but cannot be accessed: {e}")
                    log.info("This may indicate GPU passthrough is not configured correctly")
                    return False
    except Exception as e:
        log.debug(f"Device file check failed: {e}")

    # 2. AMD Device Files
    try:
        if os.path.exists("/dev/dri"):
            dri_devices = [f for f in os.listdir("/dev/dri") if f.startswith("render")]
            if dri_devices:
                log.info(f"Detected AMD/Intel GPU devices: {dri_devices}")
                return True
    except Exception as e:
        log.debug(f"DRI device check failed: {e}")

    # 3. Library Support Check
    try:
        from llama_cpp import llama_cpp
        if hasattr(llama_cpp, 'llama_supports_gpu_offload'):
            if llama_cpp.llama_supports_gpu_offload():
                log.info("Detected GPU support via llama-cpp-python (CUDA/ROCm backend available)")
                return True
            else:
                log.debug("llama-cpp-python does not support GPU offload (built for CPU-only)")
    except ImportError:
        log.debug("llama-cpp-python not yet imported, skipping library check")
    except (AttributeError, Exception) as e:
        log.debug(f"llama-cpp-python GPU check failed: {e}")

    # 4. nvidia-smi
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            gpu_name = result.stdout.strip().split('\n')[0]
            log.info(f"Detected NVIDIA GPU via nvidia-smi: {gpu_name}")
            return True
    except FileNotFoundError:
        log.debug("nvidia-smi not found in container")
    except (subprocess.TimeoutExpired, Exception) as e:
        log.debug(f"nvidia-smi check failed: {e}")

    # 5. rocm-smi
    try:
        result = subprocess.run(
            ["rocm-smi", "--showid"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            log.info("Detected AMD GPU via rocm-smi")
            return True
    except FileNotFoundError:
        log.debug("rocm-smi not found")
    except (subprocess.TimeoutExpired, Exception) as e:
        log.debug(f"rocm-smi check failed: {e}")

    log.info("No suitable GPU detected, using CPU-only profile")
    return False


def _detect_vram_mib() -> int:
    """
    Attempt to detect available VRAM in MiB using system tools.

    Methods:
    1. `nvidia-smi` query for `memory.total`.
    2. `rocm-smi` (placeholder/fallback).

    Returns:
        int: Detected VRAM in MiB, or 0 if detection failed.
    """
    # 1. nvidia-smi
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            vram_lines = result.stdout.strip().split('\n')
            if vram_lines:
                vram_mib = int(vram_lines[0])
                log.info(f"Detected NVIDIA GPU VRAM: {vram_mib} MiB")
                return vram_mib
    except Exception as e:
        log.debug(f"nvidia-smi VRAM check failed: {e}")

    # 2. rocm-smi / Other
    try:
        if os.path.exists("/dev/kfd"):
             # Placeholder for future AMD VRAM logic
            pass
    except Exception:
        pass

    log.debug("Could not detect VRAM size, returning 0")
    return 0


def _calculate_safe_context(vram_mib: int) -> int:
    """
    Calculate a safe context window size based on available VRAM.

    Formula:
      Safe Context = (VRAM - Model Size - Overhead) / Cache Per Token

    Constants (Qwen2.5/3 8B Q4_K_M):
    - Model Loaded Size: ~6000 MiB
    - System Overhead: ~1200 MiB
    - KV Cache (GQA, FP16): ~0.06 MiB/token

    Args:
        vram_mib (int): Total VRAM in MiB.

    Returns:
        int: Safe context window size (tokens), capped at 32768 and aligned to 1024.
    """
    if vram_mib <= 0:
        return 32768

    MODEL_SIZE_MIB = 6000
    SYSTEM_OVERHEAD_MIB = 1200
    KV_PER_TOKEN_MIB = 0.06

    available_mib = vram_mib - MODEL_SIZE_MIB - SYSTEM_OVERHEAD_MIB
    if available_mib <= 0:
        log.warning(f"VRAM ({vram_mib} MiB) might be too low for this model. Proceeding with caution.")
        return 2048

    safe_tokens = int(available_mib / KV_PER_TOKEN_MIB)
    final_tokens = min(safe_tokens, 32768)
    final_tokens = (final_tokens // 1024) * 1024
    
    return max(final_tokens, 2048)



def load_performance_profile() -> PerfProfile:
    """
    Load and return the effective performance profile.

    Priority order:
    1. Individual environment variable overrides (applied to selected profile)
    2. PROFILE env var (cpu_only, gpu_accel)
    3. Auto-detection (NVIDIA/AMD GPU → gpu_accel, else → cpu_only)

    Environment variable overrides:
    - MODEL, MODEL_PATH: model file path
    - LLAMACPP_CHAT_FORMAT, LLAMA_CHAT_FORMAT: chat template
    - LLAMACPP_N_CTX: context window size
    - LLAMACPP_N_BATCH: batch size
    - LLAMACPP_N_UBATCH: micro-batch size
    - LLAMACPP_N_THREADS: CPU thread count
    - LLAMACPP_NUMA: NUMA support
    - LLAMACPP_N_GPU_LAYERS: GPU layer offload count
    - LLAMACPP_USE_MLOCK: lock model in RAM
    - LLAMACPP_USE_MMAP: memory-map model file
    - LLAMACPP_F16_KV: use f16 for KV cache
    - LLAMACPP_FLASH_ATTN: enable flash attention
    - LLAMACPP_LOW_VRAM: low VRAM mode
    - LLAMACPP_ROPE_FREQ_SCALE: RoPE frequency scaling
    - LLAMACPP_ROPE_FREQ_BASE: RoPE frequency base
    - LLM_TEMP: sampling temperature
    - LLM_TOP_P: top-p sampling
    - LLM_MAX_TOKENS: max output tokens

    Returns:
        Configured PerfProfile instance with all settings resolved
    """
    # Step 1: Select base profile
    profile_name = _env_str("PROFILE", "").lower()

    if profile_name == "cpu_only":
        profile = cpu_only
        log.info("Using explicit cpu_only profile")
    elif profile_name == "gpu_accel":
        profile = gpu_accel
        log.info("Using explicit gpu_accel profile")
    elif profile_name and profile_name != "auto":
        log.warning(f"Unknown PROFILE={profile_name}, falling back to auto-detection")
        # Auto-detect
        if _detect_gpu():
            profile = gpu_accel
            log.info("Auto-detected GPU, using gpu_accel profile")
        else:
            profile = cpu_only
            log.info("No GPU detected, using cpu_only profile")
    else:
        # Auto-detect (default behavior)
        if _detect_gpu():
            profile = gpu_accel
            log.info("Auto-detected GPU, using gpu_accel profile")
        else:
            profile = cpu_only
            log.info("No GPU detected, using cpu_only profile")

    # Step 2: Create a copy to avoid mutating the preset
    from dataclasses import replace

    # Step 3: Apply environment overrides
    overrides = {}

    # Model configuration
    model_override = _env_str("MODEL_PATH") or _env_str("MODEL")
    if model_override:
        overrides["model_path"] = model_override

    chat_fmt = _env_str("LLAMACPP_CHAT_FORMAT") or _env_str("LLAMA_CHAT_FORMAT")
    if chat_fmt:
        overrides["chat_format"] = chat_fmt

    # Context and memory
    if (n_ctx := _env_int("LLAMACPP_N_CTX")) is not None:
        overrides["n_ctx"] = n_ctx
    if (n_batch := _env_int("LLAMACPP_N_BATCH")) is not None:
        overrides["n_batch"] = n_batch
    if (n_ubatch := _env_int("LLAMACPP_N_UBATCH")) is not None:
        overrides["n_ubatch"] = n_ubatch

    # Dynamic Context Adjustment (only if not manually overridden)
    if "n_ctx" not in overrides and profile.profile_name == "gpu_accel":
        vram = _detect_vram_mib()
        if vram > 0:
            safe_ctx = _calculate_safe_context(vram)
            if profile.n_ctx > safe_ctx:
                log.warning(
                    f"Profile n_ctx={profile.n_ctx} exceeds safe limit based on VRAM ({vram} MiB). "
                    f"Lowering to {safe_ctx} tokens to prevent OOM."
                )
                overrides["n_ctx"] = safe_ctx
            else:
                log.info(f"VRAM ({vram} MiB) is sufficient for requested context {profile.n_ctx}")

    # CPU settings
    if (n_threads := _env_int("LLAMACPP_N_THREADS")) is not None:
        overrides["n_threads"] = n_threads
    if (numa := _env_str("LLAMACPP_NUMA")) is not None:
        overrides["numa"] = _env_bool("LLAMACPP_NUMA")

    # GPU settings
    if (n_gpu := _env_int("LLAMACPP_N_GPU_LAYERS")) is not None:
        overrides["n_gpu_layers"] = n_gpu
    if (low_vram := _env_str("LLAMACPP_LOW_VRAM")) is not None:
        overrides["low_vram_mode"] = _env_bool("LLAMACPP_LOW_VRAM")

    # Memory management
    if (mlock := _env_str("LLAMACPP_USE_MLOCK")) is not None:
        overrides["use_mlock"] = _env_bool("LLAMACPP_USE_MLOCK")
    if (mmap := _env_str("LLAMACPP_USE_MMAP")) is not None:
        overrides["use_mmap"] = _env_bool("LLAMACPP_USE_MMAP")
    if (f16 := _env_str("LLAMACPP_F16_KV")) is not None:
        overrides["f16_kv"] = _env_bool("LLAMACPP_F16_KV")

    # Advanced features
    if (flash := _env_str("LLAMACPP_FLASH_ATTN")) is not None:
        overrides["flash_attn"] = _env_bool("LLAMACPP_FLASH_ATTN")
    if (rope_scale := _env_float("LLAMACPP_ROPE_FREQ_SCALE")) is not None:
        overrides["rope_freq_scale"] = rope_scale
    if (rope_base := _env_float("LLAMACPP_ROPE_FREQ_BASE")) is not None:
        overrides["rope_freq_base"] = rope_base

    # Inference parameters
    if (temp := _env_float("LLM_TEMP")) is not None:
        overrides["temp"] = temp
    if (top_p := _env_float("LLM_TOP_P")) is not None:
        overrides["top_p"] = top_p
    if (max_tok := _env_int("LLM_MAX_TOKENS")) is not None:
        overrides["max_tokens"] = max_tok

    # Apply all overrides
    if overrides:
        profile = replace(profile, **overrides)
        log.info(f"Applied {len(overrides)} environment override(s) to {profile.profile_name} profile")

    # Log final effective configuration
    log.info(
        f"Effective profile: {profile.profile_name} | "
        f"model={os.path.basename(profile.model_path)} | "
        f"n_ctx={profile.n_ctx} | "
        f"n_gpu_layers={profile.n_gpu_layers} | "
        f"n_threads={profile.n_threads or 'auto'} | "
        f"temp={profile.temp} | "
        f"max_tokens={profile.max_tokens}"
    )

    return profile
