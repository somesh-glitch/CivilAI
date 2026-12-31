# CivilAI — Stop Local Portable PostgreSQL 16 + PostGIS
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$pgBin = Join-Path $root "data\tools\pgsql\bin"
$pgData = Join-Path $root "data\pgdata"

if (-not (Test-Path (Join-Path $pgBin "pg_ctl.exe"))) {
    Write-Host "Portable PostgreSQL not found at $pgBin." -ForegroundColor Yellow
    exit 0
}

& (Join-Path $pgBin "pg_ctl.exe") -D $pgData -m fast stop
