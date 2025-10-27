Param(
  [string]$ComposeMain = ".\compose.yml",
  [string]$ComposeSim  = ".\compose.sim.yml",
  [int]$TimeoutSec = 60
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Import-DotEnv($path) {
  if (Test-Path $path) {
    Get-Content $path | ForEach-Object {
      if ($_ -and $_ -notmatch '^\s*#') {
        $kv = $_ -split '=', 2
        if ($kv.Length -eq 2) {
          [Environment]::SetEnvironmentVariable($kv[0], $kv[1])
        }
      }
    }
  }
}

function Wait-HttpOk($url, [int]$sec) {
  $sw = [Diagnostics.Stopwatch]::StartNew()
  while ($sw.Elapsed.TotalSeconds -lt $sec) {
    try {
      $r = Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 5
      if ($r.StatusCode -ge 200 -and $r.StatusCode -lt 300) { return $true }
    } catch {}
    Start-Sleep -Seconds 2
  }
  return $false
}

function To-Base64Url([string]$json) {
  $bytes = [System.Text.Encoding]::UTF8.GetBytes($json)
  $b64 = [Convert]::ToBase64String($bytes).TrimEnd('=').Replace('+','-').Replace('/','_')
  return $b64
}

Write-Host "==> Loading .env (if present)…"
Import-DotEnv ".\.env"

Write-Host "==> Up: runtime, mcp, insight"
docker compose -f $ComposeMain up -d --build runtime mcp insight | Write-Host

Write-Host "==> Up: opc-sim"
docker compose -f $ComposeSim up -d --build opc-sim | Write-Host

Write-Host "==> Waiting for health: runtime:8090, mcp:/health, insight:/status"
if (-not (Wait-HttpOk "http://localhost:8091/health" $TimeoutSec)) { throw "runtime (8091) not healthy" }
if (-not (Wait-HttpOk "http://localhost:8090/health" $TimeoutSec)) { throw "mcp /health not healthy" }
if (-not (Wait-HttpOk "http://localhost:8088/status" $TimeoutSec)) { throw "insight /status not healthy" }

Write-Host "==> DNS check from inside insight -> opc-sim"
docker compose exec insight sh -lc "python - <<'PY'
import socket; print('opc-sim ->', socket.gethostbyname('opc-sim'))
PY" | Write-Host

Write-Host "==> MCP initialize"
curl.exe -s -X POST http://localhost:8090/mcp `
  -H "Content-Type: application/json" `
  -H "MCP-Protocol-Version: 2025-06-18" `
  -d '{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"initialize\",\"params\":{\"protocolVersion\":\"2025-06-18\"}}' | Write-Host

Write-Host "==> MCP tools/list"
curl.exe -s -X POST http://localhost:8090/mcp `
  -H "Content-Type: application/json" `
  -H "MCP-Protocol-Version: 2025-06-18" `
  -d '{\"jsonrpc\":\"2.0\",\"id\":2,\"method\":\"tools/list\",\"params\":{}}' | Write-Host

Write-Host "==> /status"
curl.exe -s http://localhost:8088/status | Write-Host

Write-Host "==> /explain (non-stream, tools allowed)"
$payload = @{
  equipment_id = "Equipment_1"
  per_feature  = @{ Temperature=0.5; Pressure=0.1; Torque=0.9; Humidity=0.2; Voltage=0.05; Watts=0.3 }
  score        = 0.9
  threshold    = 0.8
  recent       = @{ Temperature=22.1; Pressure=1.0; Torque=76.7; Humidity=15.9; Voltage=221.1; Watts=260.0 }
} | ConvertTo-Json -Depth 5
curl.exe -s -X POST http://localhost:8088/explain -H "Content-Type: application/json" -d $payload | Write-Host

Write-Host "==> /explain/stream (SSE, tool-free)"
$pf = (ConvertTo-Json @{ Temperature=0.5; Pressure=0.1; Torque=0.9; Humidity=0.2; Voltage=0.05; Watts=0.3 })
$rv = (ConvertTo-Json @{ Temperature=22.1; Pressure=1.0; Torque=76.7; Humidity=15.9; Voltage=221.1; Watts=260.0 })
$pfb64 = To-Base64Url $pf
$rvb64 = To-Base64Url $rv
curl.exe -N "http://localhost:8088/explain/stream/get?equipment_id=Equipment_1&score=0.9&threshold=0.8&pf=$pfb64&rv=$rvb64" --max-time 8 | Write-Host

Write-Host "==> Done."

# Run with elevated PowerShell .\dev.ps1 to bring up + perform quick checks