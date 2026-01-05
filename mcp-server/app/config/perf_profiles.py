"""
Performance profile definitions for llama.cpp inference.

This module provides a single source of truth for all llama.cpp performance settings,
with two preset profiles optimized for different hardware configurations.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from typing import Optional


@dataclass
class PerfProfile:
    """
    Consolidated performance configuration for llama.cpp inference.

    All inference-related settings are captured here to avoid scattered
    environment variable reads throughout the codebase.
    """

    # Model configuration
    model_path: str = os.getenv("MODEL", "/models/Qwen3-8B-Q4_K_M.gguf")
    chat_format: Optional[str] = None

    # Context and memory settings
    n_ctx: int = 4096
    n_batch: int = 512
    n_ubatch: int = 512

    # CPU settings
    n_threads: Optional[int] = None  # None = auto-detect
    numa: bool = False

    # GPU offloading
    n_gpu_layers: int = 0
    tensor_split: Optional[list[float]] = None
    low_vram_mode: bool = False

    # Memory management
    use_mlock: bool = False
    use_mmap: bool = True
    f16_kv: bool = True

    # Advanced features
    flash_attn: bool = False
    rope_freq_scale: float = 1.0
    rope_freq_base: float = 10000.0

    # Inference parameters
    temp: float = 0.7  # Higher temperature for more varied responses
    top_p: float = 0.95
    max_tokens: int = 1024  # Longer responses for better answers

    # Profile metadata
    profile_name: str = "custom"


# Preset: CPU-only profile
# Optimized for 8-16 core CPUs with 16-32 GB RAM (e.g., Ryzen 7 5700X3D)
# Prioritizes throughput and responsiveness for CPU inference
cpu_only = PerfProfile(
    profile_name="cpu_only",
    model_path=os.getenv("MODEL", "/models/Qwen3-8B-Q4_K_M.gguf"),
    chat_format=None,

    # Context size - 8192 is good balance for CPU
    n_ctx=8192,
    # OPTIMIZED: Larger batches for better prompt processing throughput on CPU
    n_batch=2048,  # Increased from 512 - processes more tokens per batch
    n_ubatch=512,   # Increased from 256 - better parallelization

    # OPTIMIZED: Explicit thread count for Ryzen 7 5700X3D (8 cores/16 threads)
    # Use physical cores + some hyperthreads for best performance
    n_threads=12,  # Changed from None - 12 threads is optimal for 8-core Ryzen
    numa=False,     # Single-die Ryzen doesn't need NUMA

    # No GPU offloading
    n_gpu_layers=0,
    tensor_split=None,
    low_vram_mode=False,

    # OPTIMIZED: Memory management for better performance
    # Note: use_mlock=True requires IPC_LOCK capability in Docker
    # Keep it disabled to avoid permission issues
    use_mlock=False,  # Disabled - requires Docker IPC_LOCK capability
    use_mmap=True,    # Keep mmap enabled for efficient loading
    f16_kv=True,      # F16 KV cache is fine for CPU

    # Flash attention not useful on CPU
    flash_attn=False,
    rope_freq_scale=1.0,
    rope_freq_base=1000000.0,

    # OPTIMIZED: Inference params for agent-style interactions
    temp=0.3,        # Lower temp for clearer and more concise answers
    top_p=0.75,      # Medium top p for less text randomness
    max_tokens=1024,  # Allow longer, more complete answers
)


# Preset: GPU-accelerated profile
# Optimized for NVIDIA GPUs with 8-24 GB VRAM (e.g., RTX 3060, 4060 Ti, 4070)
# Prioritizes GPU offload while maintaining stability
gpu_accel = PerfProfile(
    profile_name="gpu_accel",
    model_path=os.getenv("MODEL", "/models/Qwen3-8B-Q4_K_M.gguf"),
    chat_format=None,

    # Larger context window when GPU is available
    n_ctx=32768,
    n_batch=512,
    n_ubatch=512,

    # Fewer CPU threads when GPU handles most work
    n_threads=4,
    numa=False,

    # Aggressive GPU offloading - offload all layers
    # -1 means "offload as many as possible"
    n_gpu_layers=-1,
    tensor_split=None,
    low_vram_mode=False,

    # Memory management
    use_mlock=False,
    use_mmap=True,
    f16_kv=True,

    # Flash attention can improve performance on supported GPUs
    flash_attn=True,
    rope_freq_scale=1.0,
    rope_freq_base=1000000.0,

    # Same conservative inference params
    temp=0.3,
    top_p=0.75,
    max_tokens=1024,
)


