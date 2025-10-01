import os

def hw_profile() -> str:
    # extremely simple heuristic; extend as needed
    if os.getenv("CUDA_VISIBLE_DEVICES") not in (None, "", "-1"):
        return "gpu"
    return "cpu"

def select_provider() -> dict:
    provider = os.getenv("PROVIDER", "llamacpp")
    model = os.getenv("MODEL", "models/llama3.1-8b-q4_k_m.gguf")
    base_url = os.getenv("RUNTIME_URL", "http://runtime:8080")
    return {"provider": provider, "model": model, "base_url": base_url}
