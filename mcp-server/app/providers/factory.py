import os

from .base import LlmProvider
from .llamacpp_provider import LlamaCppProvider


def build_provider() -> LlmProvider:
    provider = os.getenv("PROVIDER", "llamacpp").lower()
    runtime_url = os.getenv("RUNTIME_URL", "http://runtime:8080")
    model = os.getenv("MODEL", "/models/Qwen3-8B-Q4_K_M.gguf") #Gör möjligt att ändra model beroende på env filen

    if provider == "llamacpp":
        return LlamaCppProvider(runtime_url, model)
    raise ValueError(f"Unsupported PROVIDER={provider}")
    # elif andra kända providers