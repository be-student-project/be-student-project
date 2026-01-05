# CPU Stage (Default)
FROM python:3.14-slim AS cpu
ENV PROFILE=cpu_only
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app

RUN apt-get update && apt-get install -y --no-install-recommends \
      gcc g++ cmake make ninja-build \
      default-libmysqlclient-dev pkg-config \
      libopenblas-dev \
    && rm -rf /var/lib/apt/lists/*

RUN adduser --uid 10001 --disabled-password --gecos "" app

COPY mcp-server/app/requirements.txt /requirements.txt
RUN pip install --no-cache-dir -r /requirements.txt && rm -f /requirements.txt

WORKDIR /app
COPY mcp-server/app/ /app/
COPY shared/machine_config.json /app/

USER 10001:10001
ENV MPLCONFIGDIR=/tmp
EXPOSE 8090

HEALTHCHECK --interval=60s --timeout=2s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0) if urllib.request.urlopen('http://localhost:8090/health',timeout=2).getcode()==200 else sys.exit(1)"

CMD ["uvicorn","mcp_server:app","--host","0.0.0.0","--port","8090","--log-level","debug"]

# GPU Stage (NVIDIA CUDA)
FROM nvidia/cuda:12.9.0-devel-ubuntu22.04 AS gpu
ENV PROFILE=gpu_accel
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app
ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-pip python3-dev \
      gcc g++ cmake make ninja-build \
      default-libmysqlclient-dev pkg-config \
      git \
    && rm -rf /var/lib/apt/lists/*

RUN ln -s /usr/bin/python3 /usr/bin/python

RUN adduser --uid 10001 --disabled-password --gecos "" app

# Install dependencies with CUDA support for llama-cpp-python
# Install dependencies with CUDA support for llama-cpp-python
COPY mcp-server/app/requirements.txt /requirements.txt
ENV CMAKE_ARGS="-DGGML_CUDA=on"
# Upgrade pip and build tools to avoid mysqlclient metadata issues
RUN pip3 install --upgrade pip setuptools wheel

# Configure CUDA Stubs for build-time linking (libcuda.so.1)
# The driver is not present at build time, so we must link against the stub.
RUN ln -s /usr/local/cuda/lib64/stubs/libcuda.so /usr/local/cuda/lib64/stubs/libcuda.so.1 \
    && echo "/usr/local/cuda/lib64/stubs" > /etc/ld.so.conf.d/cuda-stubs.conf \
    && ldconfig

# Install dependencies with CUDA support for llama-cpp-python
COPY mcp-server/app/requirements.txt /requirements.txt
ENV CMAKE_ARGS="-DGGML_CUDA=on"
# Force reinstall of llama-cpp-python to ensure it picks up the CMAKE_ARGS if it was cached
# We also set LD_LIBRARY_PATH explicitly for the build command
RUN export LD_LIBRARY_PATH=$LD_LIBRARY_PATH:/usr/local/cuda/lib64/stubs \
    && pip3 install --no-cache-dir -r /requirements.txt \
    && rm -f /requirements.txt

WORKDIR /app
COPY mcp-server/app/ /app/
COPY shared/machine_config.json /app/

USER 10001:10001
ENV MPLCONFIGDIR=/tmp
EXPOSE 8090

HEALTHCHECK --interval=60s --timeout=2s --retries=3 \
  CMD python3 -c "import urllib.request,sys; sys.exit(0) if urllib.request.urlopen('http://localhost:8090/health',timeout=2).getcode()==200 else sys.exit(1)"

CMD ["uvicorn","mcp_server:app","--host","0.0.0.0","--port","8090","--log-level","debug"]

