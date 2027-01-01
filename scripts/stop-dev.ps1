# CivilAI — Stop Local Development Services
# Stops Docker Compose stack (if running) or local portable PostgreSQL, and reminds user to stop dev terminals.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
$portablePgCtl = Join-Path $root "data\tools\pgsql\bin\pg_ctl.exe"

if (Get-Command docker -ErrorAction SilentlyContinue) {
    Push-Location $root
    try {
        Write-Host "Stopping Docker Compose services (if running)..." -ForegroundColor Cyan
        docker compose --profile app down
    } finally {
        Pop-Location
    }
}

if (Test-Path $portablePgCtl) {
    Write-Host "Stopping local portable PostgreSQL..." -ForegroundColor Cyan
    & (Join-Path $root "scripts\stop-db.ps1")
}

Write-Host "Close any running uvicorn (:8000) and vite (:5173) terminal windows with Ctrl+C." -ForegroundColor Yellow
