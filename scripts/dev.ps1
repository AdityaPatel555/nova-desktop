# NOVA M1 Development Launch Helper
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$env:PATH = "$env:USERPROFILE\.cargo\bin;" + $env:PATH
$env:NOVA_PYTHON_PATH = Join-Path $repoRoot "apps\intelligence\.venv\Scripts\python.exe"
$env:NOVA_INTELLIGENCE_DIR = Join-Path $repoRoot "apps\intelligence"

if (-not (Test-Path $env:NOVA_PYTHON_PATH)) {
    throw "Python virtual environment not found at $env:NOVA_PYTHON_PATH. Create it first (see README.md)."
}

Set-Location (Join-Path $repoRoot "apps\desktop")
pnpm tauri dev
