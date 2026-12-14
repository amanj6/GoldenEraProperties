# Measure the reading engines on THIS Windows computer, with made-up documents only.
#   powershell -ExecutionPolicy Bypass -File scripts\ocr-benchmark.ps1
#   ... -Quick        one document of each kind (a few minutes)
# Takes roughly 15-60 minutes in full, depending on the computer; it can stay in the background.
# At the end it prints a short report and saves the details in data\bench\. Both contain only
# made-up documents and this computer's specs: safe to send back.
param([switch]$Quick)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location (Join-Path $Root "backend")
$py = Join-Path $Root ".venv\Scripts\python.exe"
& $py -m pip install --disable-pip-version-check -q psutil==7.2.2
$argsList = @("bench\ocr_compare.py")
if ($Quick) { $argsList += "--quick" }
$log = Join-Path $Root ("data\bench\report-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".txt")
New-Item -ItemType Directory -Force -Path (Split-Path $log) | Out-Null
& $py @argsList 2>&1 | Tee-Object -FilePath $log
Write-Host "`nReport saved to $log. Send that file (and the .json next to it)." -ForegroundColor Green
