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
    Write-Host "[bootstrap] Creating network '${NETWORK_NAME}'..."
    docker network create $NETWORK_NAME | Out-Null
}

# 3. Project Isolation
$PROJECT_NAME = "insight_bootstrap"

# 2. GPU Detection
$COMPOSE_ARGS = @("-f", "compose.bootstrap.yml")

if (Get-Command "nvidia-smi" -ErrorAction SilentlyContinue) {
    Write-Host "[bootstrap] NVIDIA GPU detected. Enabling GPU support..."
    $COMPOSE_ARGS += "-f"
    $COMPOSE_ARGS += "compose.bootstrap.gpu.yml"
}
else {
    Write-Host "[bootstrap] No NVIDIA GPU detected. Using CPU only..."
}

Write-Host "[bootstrap] 1. Generating historical data (training mode)..."
if (Test-Path "insight-backend/data/hist_with_anoms.csv") {
    Write-Host "  -> Data already exists. Skipping generation." -ForegroundColor Yellow
}
else {
    docker compose -p "$PROJECT_NAME" $COMPOSE_ARGS run --rm history-gen
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

Write-Host "[bootstrap] 2. Training model..."
if (Test-Path "insight-backend/models/lstm_ae.pt") {
    Write-Host "  -> Model already exists. Skipping training." -ForegroundColor Yellow
}
else {
    docker compose -p "$PROJECT_NAME" $COMPOSE_ARGS run --rm trainer
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

Write-Host "[bootstrap] Setup Complete!"
Write-Host "You can now run the main stack. We recommend using './start.ps1' to also auto-detect GPU."
