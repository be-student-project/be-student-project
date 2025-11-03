"""
Provider factory for the MCP server.

Builds an in-process llama.cpp provider using configuration derived from
environment variables. No HTTP/OpenAI-compatible endpoints are used.
"""

from __future__ import annotations

from typing import Any

from ..config import select_provider
from .base import LlmProvider
from .llamacpp_provider import LlamaCppProvider


def build_provider() -> LlmProvider:
    """
    Construct and return a configured LlmProvider instance.
    """
    cfg: dict[str, Any] = select_provider()
    kind = str(cfg.get("provider", "llamacpp")).lower()

    if kind == "llamacpp":
        return LlamaCppProvider(
            model_path=cfg["model_path"],
            chat_format=cfg.get("chat_format"),
            n_ctx=int(cfg.get("n_ctx", 4096)),
            n_gpu_layers=int(cfg.get("n_gpu_layers", 0)),
            n_threads=cfg.get("n_threads"),
        )

    raise ValueError(f"Unsupported PROVIDER={kind}")
