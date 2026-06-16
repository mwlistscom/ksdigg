# =============================================================================
#  King Soopers Scraper - one-time setup
#  Creates the virtual environment, installs dependencies, downloads the
#  Playwright browser, and creates the local data folders.
#
#  Run from a PowerShell prompt in this folder:
#      powershell -ExecutionPolicy Bypass -File setup.ps1
# =============================================================================
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "=== King Soopers Scraper setup ===" -ForegroundColor Cyan

# --- 1. Locate a Python 3 interpreter -------------------------------------
function Resolve-Python {
    # Prefer the 'py' launcher, then python / python3 on PATH.
    if (Get-Command py -ErrorAction SilentlyContinue) {
        try { & py -3 --version *> $null; if ($LASTEXITCODE -eq 0) { return @("py", "-3") } } catch {}
    }
    foreach ($name in @("python", "python3")) {
        if (Get-Command $name -ErrorAction SilentlyContinue) {
            try {
                $v = & $name --version 2>&1
                if ($LASTEXITCODE -eq 0 -and "$v" -match "Python 3" -and "$v" -notmatch "not found") {
                    return @($name)
                }
            } catch {}
        }
    }
    return $null
}

$py = Resolve-Python
if (-not $py) {
    Write-Host ""
    Write-Host "[!] No Python 3 interpreter found." -ForegroundColor Red
    Write-Host "    Install Python 3.10+ and re-run this script:" -ForegroundColor Yellow
    Write-Host "      winget install Python.Python.3.12" -ForegroundColor Yellow
    Write-Host "      (or download from https://www.python.org/downloads/)" -ForegroundColor Yellow
    exit 1
}
$pyExe  = $py[0]
$pyPre  = @(); if ($py.Length -gt 1) { $pyPre = $py[1..($py.Length - 1)] }
Write-Host ("[*] Using Python: " + (& $pyExe @pyPre --version 2>&1)) -ForegroundColor Green

# --- 2. Create the virtual environment ------------------------------------
$venvPy = Join-Path $PSScriptRoot "venv\Scripts\python.exe"
if (Test-Path $venvPy) {
    Write-Host "[*] venv already exists - reusing it."
} else {
    Write-Host "[*] Creating virtual environment in .\venv ..."
    & $pyExe @pyPre -m venv venv
}

# --- 3. Install dependencies ----------------------------------------------
Write-Host "[*] Upgrading pip ..."
& $venvPy -m pip install --upgrade pip --quiet

Write-Host "[*] Installing Python packages (requirements.txt) ..."
& $venvPy -m pip install -r requirements.txt

Write-Host "[*] Downloading the Playwright Chromium browser (this can take a minute) ..."
& $venvPy -m playwright install chromium

# --- 4. Create local data folders -----------------------------------------
New-Item -ItemType Directory -Force -Path "chrome_profile", "debug_dumps" | Out-Null

Write-Host ""
Write-Host "=== Setup complete! ===" -ForegroundColor Cyan
Write-Host "Launch the app by double-clicking run_gui.bat, or run:" -ForegroundColor Green
Write-Host "    .\venv\Scripts\python.exe gui.py" -ForegroundColor Green
