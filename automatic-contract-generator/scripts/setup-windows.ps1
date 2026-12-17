# Set up the contract generator on the Windows computer that hosts it (no Docker needed).
#
#   powershell -ExecutionPolicy Bypass -File scripts\setup-windows.ps1
#   ... -WithPaddle          also install the optional PaddleOCR engine and its models (~850 MB)
#   ... -StartWithWindows    start the app automatically when this Windows account signs in
#
# Before running, install (all free):
#   - Python 3.12 from python.org (tick "Add python.exe to PATH")
#   - Tesseract OCR: the UB Mannheim installer (github.com/UB-Mannheim/tesseract/wiki)
#   - Node.js LTS from nodejs.org (only needed once, to build the screens)
#
# Safe to run again: it keeps an existing .env and data folder.
# Nothing here sends documents anywhere; the only downloads are packages (and models with -WithPaddle).

param([switch]$WithPaddle, [switch]$StartWithWindows)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Stop-Setup($msg) { Write-Host "`nSetup stopped: $msg" -ForegroundColor Red; exit 1 }
function Step($msg) { Write-Host "`n== $msg" -ForegroundColor Cyan }

Step "Checking this computer"
$py = $null
foreach ($cand in @("py -3.12", "python")) {
    try {
        $v = & cmd /c "$cand --version 2>&1"
        if ($v -match "Python 3\.(1[2-3])") { $py = $cand; break }
    } catch {}
}
if (-not $py) { Stop-Setup "Python 3.12 wasn't found. Install it from python.org (tick 'Add python.exe to PATH'), then run this again." }
Write-Host "Python: $v"

$tess = (Get-Command tesseract -ErrorAction SilentlyContinue).Source
if (-not $tess -and (Test-Path "C:\Program Files\Tesseract-OCR\tesseract.exe")) { $tess = "C:\Program Files\Tesseract-OCR\tesseract.exe" }
if (-not $tess) { Stop-Setup "Tesseract wasn't found. Install it with the UB Mannheim installer, then run this again." }
Write-Host "Tesseract: $tess"

$os = Get-CimInstance Win32_OperatingSystem
$ramGB = [math]::Round($os.TotalVisibleMemorySize / 1MB, 1)
$freeGB = [math]::Round((Get-PSDrive ((Get-Item $Root).PSDrive.Name)).Free / 1GB, 1)
$cpu = (Get-CimInstance Win32_Processor | Select-Object -First 1).Name
Write-Host "Windows: $($os.Caption) $($os.Version)"
Write-Host "Processor: $cpu"
Write-Host "Memory: $ramGB GB; free disk: $freeGB GB"
if ($freeGB -lt 2) { Stop-Setup "Less than 2 GB free on this drive. Free some space first." }
if ($WithPaddle -and $ramGB -lt 4) { Stop-Setup "PaddleOCR needs about 4 GB of memory in total; this computer has $ramGB GB. Run without -WithPaddle (Tesseract only)." }

Step "App environment (.venv)"
if (-not (Test-Path ".venv\Scripts\python.exe")) { & cmd /c "$py -m venv .venv"; if ($LASTEXITCODE) { Stop-Setup "Couldn't create .venv." } }
& .venv\Scripts\python.exe -m pip install --disable-pip-version-check -q -r backend\requirements.txt
if ($LASTEXITCODE) { Stop-Setup "Installing the app's packages failed (see the message above)." }

Step "Screens (built once)"
if (Test-Path "frontend\dist\index.html") {
    Write-Host "Already built."
} else {
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { Stop-Setup "Node.js wasn't found. Install Node.js LTS from nodejs.org, then run this again." }
    Push-Location frontend
    & npm ci --silent; if ($LASTEXITCODE) { Pop-Location; Stop-Setup "npm ci failed." }
    & npm run build; if ($LASTEXITCODE) { Pop-Location; Stop-Setup "Building the screens failed." }
    Pop-Location
}

Step "Data folder (only this Windows account can open it)"
$data = Join-Path $Root "data"
New-Item -ItemType Directory -Force -Path $data | Out-Null
& icacls $data /inheritance:r /grant:r "$($env:USERNAME):(OI)(CI)F" /grant:r "SYSTEM:(OI)(CI)F" | Out-Null
Write-Host $data

Step "Settings (.env)"
if (Test-Path ".env") {
    Write-Host ".env already exists: left unchanged."
} else {
    $lines = Get-Content ".env.example"
    $lines = $lines -replace '^TRUST_PROXY=.*', 'TRUST_PROXY=true'
    $lines += ""
    $lines += "# Windows host"
    $lines += "TESSERACT_CMD=$tess"
    $lines += "DATA_DIR=$data"
    $lines += "# One-computer setup: SQLite in the private data folder, reached only through Caddy (docs\WINDOWS.md)."
    $lines += "DEPLOYMENT=single-computer"
    $lines += "HOST=127.0.0.1"
    $lines += "DATABASE_URL=sqlite:///" + ((Join-Path $data "app.db") -replace "\\", "/")
    Set-Content -Path ".env" -Value $lines -Encoding utf8
    & icacls ".env" /inheritance:r /grant:r "$($env:USERNAME):F" /grant:r "SYSTEM:F" | Out-Null
    Write-Host "Created .env (only this Windows account can read it). Fill in PUBLIC_URL: see docs\WINDOWS.md."
}

Step "Reading engines"
Push-Location backend
if ($WithPaddle) { & ..\.venv\Scripts\python.exe -m app.cli setup-ocr }
else { & ..\.venv\Scripts\python.exe -m app.cli setup-ocr --skip-paddle }
$ocrExit = $LASTEXITCODE
Pop-Location
if ($ocrExit) { Write-Host "Reading-engine setup didn't finish (message above). Tesseract and typing details in still work." -ForegroundColor Yellow }

if ($StartWithWindows) {
    Step "Start when Windows starts"
    $startup = [Environment]::GetFolderPath("Startup")
    $sh = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $startup "Golden Era Contracts.lnk"))
    $sh.TargetPath = Join-Path $Root "scripts\start-contracts.bat"
    $sh.WorkingDirectory = $Root
    $sh.WindowStyle = 7  # minimised
    $sh.Save()
    Write-Host "Added a shortcut to $startup"
}

Step "Checks"
Push-Location backend
& ..\.venv\Scripts\python.exe -m app.cli check-config
& ..\.venv\Scripts\python.exe -m app.cli check-ocr
Pop-Location

Write-Host "`nNext: fill in .env (docs\WINDOWS.md), then double-click scripts\start-contracts.bat." -ForegroundColor Green
