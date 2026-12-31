# CivilAI — Local Environment Check Script (read-only)
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot

Write-Host "=== CivilAI Environment Check ===" -ForegroundColor Cyan
Write-Host "OS: $([System.Environment]::OSVersion.VersionString) ($([System.Environment]::GetEnvironmentVariable('PROCESSOR_ARCHITECTURE')))"
Write-Host "Git: $(git --version 2>&1)"
Write-Host "Node: $(node --version 2>&1)"
Write-Host "npm.cmd: $(& npm.cmd --version 2>&1)"

$venvPy = Join-Path $root "services\api\.venv\Scripts\python.exe"
if (Test-Path $venvPy) {
    Write-Host "Backend venv Python: $(& $venvPy --version 2>&1)" -ForegroundColor Green
} else {
    Write-Host "Backend venv Python: NOT FOUND ($venvPy)" -ForegroundColor Yellow
}

if (Get-Command docker -ErrorAction SilentlyContinue) {
    Write-Host "Docker: $(docker --version 2>&1)" -ForegroundColor Green
} else {
    Write-Host "Docker: NOT INSTALLED (required for docker compose PostgreSQL+PostGIS)" -ForegroundColor Yellow
}

if (Get-Command psql -ErrorAction SilentlyContinue) {
    Write-Host "psql: $(psql --version 2>&1)" -ForegroundColor Green
} else {
    Write-Host "psql: NOT INSTALLED (optional if using Docker PostgreSQL)" -ForegroundColor Yellow
}

Write-Host "`n--- Port Availability ---" -ForegroundColor Cyan
foreach ($p in @(5173, 8000, 5432)) {
    $inUse = Get-NetTCPConnection -LocalPort $p -ErrorAction SilentlyContinue
    if ($inUse) {
        Write-Host "Port ${p}: IN USE" -ForegroundColor Yellow
    } else {
        Write-Host "Port ${p}: AVAILABLE" -ForegroundColor Green
    }
}

Write-Host "`n--- Disk Free Space ---" -ForegroundColor Cyan
Get-PSDrive -PSProvider FileSystem | ForEach-Object {
    Write-Host "$($_.Name): $([math]::Round($_.Free/1GB, 2)) GB free"
}
