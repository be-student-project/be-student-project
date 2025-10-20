param([int]$Equip=3,[double]$Interval=1.0)
$ErrorActionPreference = "Stop"

function Load-DotEnv($path){
  if(-not (Test-Path $path)){ return }
  Get-Content $path | Where-Object {$_ -and $_ -notmatch '^\s*#'} | ForEach-Object {
    $k,$v = $_ -split '=',2
    if($v){ [Environment]::SetEnvironmentVariable($k,$v,"Process") }
  }
}

# Start simulator
Push-Location simulator
if(-not (Test-Path ".\.venv")){ Write-Host "Simulator venv missing" -ForegroundColor Yellow }
Start-Process powershell -ArgumentList "-NoExit","-Command",". .\.venv\Scripts\Activate.ps1; python .\main.py --equip $Equip --interval $Interval"
Pop-Location

# Start insight-backend
Push-Location insight-backend
Load-DotEnv ".\.env"
Start-Process powershell -ArgumentList "-NoExit","-Command",". ..\ .venv-insight\Scripts\Activate.ps1; uvicorn api.server:app --host 0.0.0.0 --port 8088 --reload"
Pop-Location

# Run with .\dev.ps1 -Equip 3 -Interval 1.0
