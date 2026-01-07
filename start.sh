#!/usr/bin/env bash
set -euo pipefail

# 1. Pre-flight Check: Is Docker Running?
if ! docker info > /dev/null 2>&1; then
    echo "Error: Docker is not running or not accessible."
    echo "Please start Docker Desktop and try again."
    exit 1
fi


# 2. Network Check
NETWORK_NAME="insight-network"
if ! docker network ls --filter name=^${NETWORK_NAME}$ -q | grep -q .; then
    echo "[start] Creating network '${NETWORK_NAME}'..."
    docker network create "$NETWORK_NAME" > /dev/null
fi

COMPOSE_FILES="-f compose.yml"

# 1. GPU Detection
if command -v nvidia-smi &> /dev/null; then
    echo "[start] NVIDIA GPU detected. Enabling GPU support..."
    COMPOSE_FILES="$COMPOSE_FILES -f compose.gpu.yml"
else
    echo "[start] No NVIDIA GPU detected. Using CPU only..."
fi

# 2. Add OPC UA Simulator (optional but recommended default)
echo "[start] Adding OPC UA Simulator..."
COMPOSE_FILES="$COMPOSE_FILES -f compose.sim.yml"

echo "[start] Starting stack..."
# Ensure we use the default project name but with our constructed file list
docker compose --progress=plain $COMPOSE_FILES up -d --build

echo "[start] Stack is running!"
