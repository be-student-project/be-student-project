import os
from .llamacpp_provider import LlamaCppProvider
from .base import LlmProvider

def build_provider() -> LlmProvider:
    provider = os.getenv("PROVIDER", "llamacpp").lower()
    runtime_url = os.getenv("RUNTIME_URL", "http://runtime:8080")
    model = os.getenv("MODEL", "/models/llama3.1-8b-q4_k_m.gguf")

    if provider == "llamacpp":
        return LlamaCppProvider(runtime_url, model)
    # Placeholders for future: vllm, nim, ollama
    # elif provider == "vllm": ...
    # elif provider == "nim": ...
    # elif provider == "ollama": ...
    raise ValueError(f"Unsupported PROVIDER={provider}")
