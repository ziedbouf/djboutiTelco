<#
    bootstrap.ps1 - one-shot setup of the CDR Decoding Toolkit on a Windows workstation.

    Installs the prerequisite command-line tools (Git, Python 3, GNU Make) using
    winget (the Windows Package Manager, bundled with Windows 10/11), creates the
    working folders, builds the Python virtual environment and installs the
    project dependencies from requirements.txt.

    It is safe to re-run: tools that are already present are skipped.

    Usage (from the project root, in PowerShell):
        powershell -NoProfile -ExecutionPolicy Bypass -File scripts\bootstrap.ps1

    Or, once GNU Make is installed:
        make bootstrap
#>

$ErrorActionPreference = "Stop"

# --- pretty output helpers --------------------------------------------------
function Write-Step($msg) { Write-Host "`n==> $msg" -ForegroundColor Cyan }
function Write-Ok($msg)   { Write-Host "    [ok]  $msg" -ForegroundColor Green }
function Write-Warn2($msg){ Write-Host "    [!]   $msg" -ForegroundColor Yellow }

# --- helpers ----------------------------------------------------------------
function Test-Tool($name) {
    return [bool](Get-Command $name -ErrorAction SilentlyContinue)
}

# Re-read PATH from the registry so tools installed in this run become usable
# without opening a new terminal.
function Update-SessionPath {
    $machine = [System.Environment]::GetEnvironmentVariable("Path", "Machine")
    $user    = [System.Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = ($machine, $user | Where-Object { $_ }) -join ";"
}

function Install-WingetPackage($id, $displayName) {
    Write-Step "Installing $displayName ($id)"
    winget install --exact --id $id --source winget `
        --accept-source-agreements --accept-package-agreements `
        --silent --disable-interactivity
    if ($LASTEXITCODE -ne 0) {
        # winget returns non-zero when the package is already installed / no upgrade
        Write-Warn2 "winget returned exit code $LASTEXITCODE for $id (often 'already installed' - continuing)"
    }
    Update-SessionPath
}

# Ensure a tool exists; install it via winget if missing.
function Ensure-Tool($cmd, $wingetId, $displayName) {
    if (Test-Tool $cmd) {
        Write-Ok "$displayName already installed ($((Get-Command $cmd).Source))"
        return
    }
    Install-WingetPackage $wingetId $displayName
    Update-SessionPath
    if (Test-Tool $cmd) {
        Write-Ok "$displayName installed"
    } else {
        Write-Warn2 "$displayName not visible on PATH yet - you may need to open a NEW terminal and re-run."
    }
}

# --- 0. locate the project root (parent of this script's folder) ------------
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
Write-Host "CDR Decoding Toolkit - Windows bootstrap" -ForegroundColor White
Write-Host "Project root: $root"

# --- 1. check winget is available -------------------------------------------
Write-Step "Checking for winget (Windows Package Manager)"
if (-not (Test-Tool "winget")) {
    Write-Warn2 "winget was not found."
    Write-Host  "    Install 'App Installer' from the Microsoft Store (which provides winget),"
    Write-Host  "    then re-run this script. Store link: https://aka.ms/getwinget"
    Write-Host  "    Alternatively install the tools manually - see SETUP.md."
    exit 1
}
Write-Ok "winget available"

# --- 2. install the command-line tools --------------------------------------
Ensure-Tool "git"    "Git.Git"            "Git"
Ensure-Tool "python" "Python.Python.3.12" "Python 3"
# GNU Make: try the modern ezwinports build; fall back to GnuWin32 if needed.
if (Test-Tool "make") {
    Write-Ok "GNU Make already installed ($((Get-Command make).Source))"
} else {
    Install-WingetPackage "ezwinports.make" "GNU Make"
    if (-not (Test-Tool "make")) { Install-WingetPackage "GnuWin32.Make" "GNU Make (GnuWin32)" }
    if (Test-Tool "make") { Write-Ok "GNU Make installed" }
    else { Write-Warn2 "GNU Make not on PATH yet - open a new terminal and re-run 'make doctor'." }
}

# --- 3. create the working folders ------------------------------------------
Write-Step "Creating working folders (source, destination)"
foreach ($d in @("source", "destination")) {
    if (-not (Test-Path $d)) { New-Item -ItemType Directory -Path $d | Out-Null; Write-Ok "created $d/" }
    else { Write-Ok "$d/ exists" }
}

# --- 4. resolve a Python interpreter ----------------------------------------
Write-Step "Setting up the Python virtual environment (.venv)"
$py = $null
if (Test-Tool "python") { $py = "python" }
elseif (Test-Tool "py") { $py = "py" }

if (-not $py) {
    Write-Warn2 "Python not visible on PATH yet. Open a NEW terminal and run:  make install"
} else {
    if (-not (Test-Path ".venv")) {
        & $py -m venv .venv
        Write-Ok "created .venv"
    } else {
        Write-Ok ".venv exists"
    }
    $venvPy = Join-Path $root ".venv\Scripts\python.exe"
    Write-Step "Installing Python dependencies from requirements.txt"
    & $venvPy -m pip install --upgrade pip
    & $venvPy -m pip install -r requirements.txt
    Write-Ok "dependencies installed (pycrate, duckdb)"
}

# --- 5. summary --------------------------------------------------------------
Write-Step "Verifying tools"
$tools = @(
    @{ n = "git";    c = "git --version" },
    @{ n = "make";   c = "make --version" },
    @{ n = "python"; c = "python --version" }
)
foreach ($t in $tools) {
    if (Test-Tool $t.n) {
        $ver = (& cmd /c "$($t.c) 2>&1" | Select-Object -First 1)
        Write-Ok "$($t.n): $ver"
    } else {
        Write-Warn2 "$($t.n): NOT found on PATH (open a new terminal, then run 'make doctor')"
    }
}

Write-Host "`nDone. Next steps:" -ForegroundColor White
Write-Host "  1) If any tool showed [!], close this window and open a NEW terminal."
Write-Host "  2) make sample     # decode the bundled AIR sample"
Write-Host "  3) make ccn        # decode the bundled CCN sample"
Write-Host "  4) make duckdb     # load decoded data into destination/cdr.duckdb"
Write-Host "  5) make duck       # open the web SQL viewer (use PORT=8777 if 8000 is busy)"
