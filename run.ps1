# Windows equivalent of `make run` (PowerShell):  .\run.ps1
$ErrorActionPreference = "Stop"
docker build -t voiceguard:1.0.0 .
if ($LASTEXITCODE -ne 0) { Write-Error "docker build failed"; exit $LASTEXITCODE }
New-Item -ItemType Directory -Force -Path "$PWD\out" | Out-Null
docker run --rm -v "${PWD}\out:/app/out" voiceguard:1.0.0
if ($LASTEXITCODE -ne 0) { Write-Error "voiceguard run failed (exit $LASTEXITCODE)"; exit $LASTEXITCODE }
Write-Host "Dashboard: out\report.html   Metrics: out\metrics.json"
