FROM python:3.14-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_ROOT_USER_ACTION=ignore
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    default-libmysqlclient-dev \
    pkg-config \
    && rm -rf /var/lib/apt/lists/*
RUN python -m pip install -U pip
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# CPU Stage
FROM base AS cpu
# Install CPU-only torch to save space
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu "torch>=2.6,<2.10"
COPY . /app
EXPOSE 8088
CMD ["uvicorn","api.server:app","--host","0.0.0.0","--port","8088","--loop","asyncio","--http","h11"]

# GPU Stage
FROM base AS gpu
# Install standard torch (includes CUDA support)
RUN pip install --no-cache-dir "torch>=2.6,<2.10"
COPY . /app
EXPOSE 8088
CMD ["uvicorn","api.server:app","--host","0.0.0.0","--port","8088","--loop","asyncio","--http","h11"]
