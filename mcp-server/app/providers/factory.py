import os
from .llamacpp_provider import LlamaCppProvider
from .base import LlmProvider

def build_provider() -> LlmProvider:
    provider = os.getenv("PROVIDER", "llamacpp").lower()
    runtime_url = os.getenv("RUNTIME_URL", "http://runtime:8080")
    model = os.getenv("MODEL", "/models/Qwen3-8B-Q4_K_M.gguf")

    if provider == "llamacpp":
        return LlamaCppProvider(runtime_url, model)
    raise ValueError(f"Unsupported PROVIDER={provider}")
