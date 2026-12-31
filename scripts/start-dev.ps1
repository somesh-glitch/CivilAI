# CivilAI — Start Local Development Servers
# Starts PostgreSQL+PostGIS (portable local OR Docker Compose), FastAPI (:8000), and Vite (:5173).
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$apiDir = Join-Path $root "services\api"
$webDir = Join-Path $root "apps\web"
$venvPy = Join-Path $apiDir ".venv\Scripts\python.exe"
$portablePgCtl = Join-Path $root "data\tools\pgsql\bin\pg_ctl.exe"

if (-not (Test-Path $venvPy)) {
    throw "Backend venv not found. Run: powershell -ExecutionPolicy Bypass -File scripts\install.ps1"
}

if (Test-Path $portablePgCtl) {
    Write-Host "Starting local portable PostgreSQL 16 + PostGIS..." -ForegroundColor Cyan
    & (Join-Path $root "scripts\start-db.ps1")
} elseif (Get-Command docker -ErrorAction SilentlyContinue) {
    Write-Host "Starting PostgreSQL + PostGIS Docker container..." -ForegroundColor Cyan
    Push-Location $root
    try { docker compose up -d db } finally { Pop-Location }
} else {
    Write-Host "No local PostgreSQL or Docker found — ensure DATABASE_URL in .env is reachable." -ForegroundColor Yellow
}

Write-Host "Starting FastAPI backend on http://localhost:8000 ..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$apiDir'; & '$venvPy' -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000"

Write-Host "Starting Vite frontend on http://localhost:5173 ..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$webDir'; npm.cmd run dev"

Write-Host "Launched CivilAI dev windows. API docs: http://localhost:8000/docs | UI: http://localhost:5173" -ForegroundColor Green
