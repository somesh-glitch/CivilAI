# CivilAI — Local Development Installation Script
# Safe to re-run (idempotent). Does NOT install system-level or licensed software.
param(
    [switch]$WithMvpExtras,
    [string]$PythonVersion = "3.13"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$apiDir = Join-Path $root "services\api"
$webDir = Join-Path $root "apps\web"
$venvDir = Join-Path $apiDir ".venv"
$venvPy = Join-Path $venvDir "Scripts\python.exe"

Write-Host "=== CivilAI Install ===" -ForegroundColor Cyan

# 1. Create .env from .env.example if missing
$envFile = Join-Path $root ".env"
if (-not (Test-Path $envFile)) {
    Copy-Item (Join-Path $root ".env.example") $envFile
    Write-Host "Created .env from .env.example (update secrets before real use)." -ForegroundColor Yellow
}

# 2. Create Python virtual environment
if (-not (Test-Path $venvPy)) {
    Write-Host "Creating Python $PythonVersion venv at $venvDir ..."
    py "-$PythonVersion" -m venv $venvDir
} else {
    Write-Host "Existing venv found at $venvDir."
}

& $venvPy -m pip install --upgrade pip

# 3. Install backend dependencies
Push-Location $apiDir
try {
    if ($WithMvpExtras) {
        Write-Host "Installing backend core + MVP engineering groups ..."
        & $venvPy -m pip install -e ".[mvp]"
    } else {
        Write-Host "Installing backend core + dev dependencies ..."
        & $venvPy -m pip install -e ".[dev]"
    }
} finally {
    Pop-Location
}

# 4. Install frontend dependencies via npm.cmd (works even under default PS ExecutionPolicy)
Push-Location $webDir
try {
    Write-Host "Installing frontend dependencies ..."
    & npm.cmd install
} finally {
    Pop-Location
}

Write-Host "`nDone! Run scripts\check-env.ps1 to inspect status." -ForegroundColor Green
