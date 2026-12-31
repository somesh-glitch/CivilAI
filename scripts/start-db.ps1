# CivilAI — Start Local Portable PostgreSQL 16 + PostGIS
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$pgBin = Join-Path $root "data\tools\pgsql\bin"
$pgData = Join-Path $root "data\pgdata"
$pgLog = Join-Path $root "data\postgres.log"

if (-not (Test-Path (Join-Path $pgBin "pg_ctl.exe"))) {
    throw "Portable PostgreSQL binaries not found at $pgBin."
}
if (-not (Test-Path (Join-Path $pgData "PG_VERSION"))) {
    throw "PostgreSQL cluster not initialized at $pgData."
}

$status = & (Join-Path $pgBin "pg_ctl.exe") -D $pgData status 2>&1
if ($LASTEXITCODE -eq 0) {
    Write-Host "PostgreSQL is already running." -ForegroundColor Green
    exit 0
}

Write-Host "Starting PostgreSQL 16 + PostGIS on 127.0.0.1:5432 ..." -ForegroundColor Cyan
& (Join-Path $pgBin "pg_ctl.exe") -D $pgData -l $pgLog -o "-p 5432" start
& (Join-Path $pgBin "pg_isready.exe") -h 127.0.0.1 -p 5432
