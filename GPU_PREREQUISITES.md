# GPU Prerequisites

To use GPU acceleration with the Insight MCP Server, ensure your system meets the following requirements.

## NVIDIA GPUs

### Windows (WSL2)
1.  **NVIDIA Drivers**: Install the latest [Game Ready or Studio Driver](https://www.nvidia.com/Download/index.aspx) for your GPU on Windows.
    *   *Note: Do not install NVIDIA drivers inside WSL2. The Windows host drivers are automatically projected into WSL2.*
2.  **WSL2**: Ensure you are running WSL2.
    *   Update WSL: `wsl --update`
3.  **Docker Desktop**:
    *   Install Docker Desktop for Windows.
    *   Go to **Settings > Resources > WSL 2 integration** and enable it for your distro (e.g., Ubuntu).

### Linux (Native)
1.  **NVIDIA Drivers**: Install proprietary NVIDIA drivers (ver 535+ recommended).
2.  **Docker Engine**: Install Docker Engine.
3.  **NVIDIA Container Toolkit**:
    *   Follow the guide: [Installing the NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html)
    *   Configure the runtime:
        ```bash
        sudo nvidia-ctk runtime configure --runtime=docker
        sudo systemctl restart docker
        ```

## AMD GPUs

### Linux (Native)
*   **ROCm**: Install ROCm 5.x or 6.x drivers.
*   **Docker device**: Ensure you can access `/dev/kfd` and `/dev/dri`.
*   *Note: Official support is primarily for Linux. WSL2 support for ROCm in Docker is experimental/limited.*

### Windows (WSL2)
*   *Experimental*: Requires consistent DirectML or ROCm setup which is complex to manage via Docker on WSL2 currently for `llama-cpp-python`. We recommend using CPU or NVIDIA for WSL2 at this time, or running the server natively on Windows without Docker if using AMD.

## Verification

To check if Docker can see your GPU:

**NVIDIA**:
```bash
docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi
```
Should output your GPU details.

## Hardware Recommendations

### VRAM Requirements for Qwen 8B
The default configuration uses a context window of **32,768 tokens**.
*   **16 GB VRAM** (e.g., RTX 4080, A4000) is adequate and recommended.
    *   The system dynamically detects VRAM and ensures context fits.
    *   With ~16GB, you can confidently run full 32k context.
*   **< 12 GB VRAM**: The system will automatically reduce the context window to prevent crashes.
    *   E.g., with 8GB VRAM, context might be limited to ~8k tokens.
*   **> 24 GB VRAM**: Capable of extremely large contexts (beyond 32k if configured).

**Calculated Memory Usage:**
*   Model (Q4_K_M): ~5.8 GB
*   System Overhead: ~1-2 GB
*   Context (GQA): ~0.06 MB per token
*   *Result*: 32k tokens requires ~2 GB additional VRAM (Total ~9-10 GB).


## Running with GPU Support

Once prerequisites are met, enable GPU support in the stack:

```bash
docker compose -f compose.yml -f compose.gpu.yml up -d --build
```

*   `compose.gpu.yml` adds the device reservation and ensures the container is built with GPU support.
*   The `--build` flag is crucial to ensure the Python bindings are compiled with CUDA/ROCm support.
