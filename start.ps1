$ErrorActionPreference = "Stop"

try {
    $null = docker info 2>&1
    if ($LASTEXITCODE -ne 0) { throw "Docker connection failed" }
}
catch {
    Write-Host "Error: Docker is not running or not accessible." -ForegroundColor Red
    Write-Host "Please start Docker Desktop and try again."
    exit 1
}


# 2. Network Check
$NETWORK_NAME = "insight-network"
if (!(docker network ls --filter name=^${NETWORK_NAME}$ -q)) {
    Write-Host "[start] Creating network '${NETWORK_NAME}'..."
    docker network create $NETWORK_NAME | Out-Null
}

$COMPOSE_ARGS = @("-f", "compose.yml")

# 1. GPU Detection
if (Get-Command "nvidia-smi" -ErrorAction SilentlyContinue) {
    Write-Host "[start] NVIDIA GPU detected. Enabling GPU support..."
    $COMPOSE_ARGS += "-f"
    $COMPOSE_ARGS += "compose.gpu.yml"
}
else {
    Write-Host "[start] No NVIDIA GPU detected. Using CPU only..."
}

# 2. Add OPC UA Simulator (optional but recommended default)
Write-Host "[start] Adding OPC UA Simulator..."
$COMPOSE_ARGS += "-f"
$COMPOSE_ARGS += "compose.sim.yml"

Write-Host "[start] Starting stack..."
docker compose --progress=plain $COMPOSE_ARGS up -d --build
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "[start] Stack is running!"
