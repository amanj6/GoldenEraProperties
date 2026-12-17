# Install the reading engines on the Windows computer that hosts the app.
#   powershell -ExecutionPolicy Bypass -File scripts\setup-ocr.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\setup-ocr.ps1 --skip-paddle   # Tesseract only
# Needs Tesseract (UB Mannheim installer) and the app's environment (.venv) set up first:
# see scripts\setup-windows.ps1.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location (Join-Path $Root "backend")
& (Join-Path $Root ".venv\Scripts\python.exe") -m app.cli setup-ocr @args
exit $LASTEXITCODE
