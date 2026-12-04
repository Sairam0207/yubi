# Windows equivalent of `make run` (PowerShell):  .\run.ps1
$ErrorActionPreference = "Stop"
docker build -t voiceguard:1.0.0 .
New-Item -ItemType Directory -Force -Path "$PWD\out" | Out-Null
docker run --rm -v "${PWD}\out:/app/out" voiceguard:1.0.0
Write-Host "Dashboard: out\report.html   Metrics: out\metrics.json"
