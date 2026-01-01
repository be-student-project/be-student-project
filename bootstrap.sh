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
    echo "[bootstrap] Creating network '${NETWORK_NAME}'..."
    docker network create "$NETWORK_NAME" > /dev/null
fi

# 3. Project Isolation
# We use a distinct project name 'insight_bootstrap' so that your main stack (default name)
# and this bootstrap stack are not considered "orphans" of each other.
PROJECT_NAME="insight_bootstrap"

# 2. GPU Detection
COMPOSE_FILES="-f compose.bootstrap.yml"
if command -v nvidia-smi &> /dev/null; then
    echo "[bootstrap] NVIDIA GPU detected. Enabling GPU support..."
    COMPOSE_FILES="$COMPOSE_FILES -f compose.bootstrap.gpu.yml"
else
    echo "[bootstrap] No NVIDIA GPU detected. Using CPU only..."
fi

echo "[bootstrap] 1. Generating historical data (training mode)..."
docker compose -p "$PROJECT_NAME" $COMPOSE_FILES run --rm history-gen

echo "[bootstrap] 2. Training model..."
docker compose -p "$PROJECT_NAME" $COMPOSE_FILES run --rm trainer

echo "[bootstrap] Setup Complete!"
echo "You can now run the main stack. We recommend using './start.sh' to also auto-detect GPU."
