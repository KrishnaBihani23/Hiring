# Starts the local development setup:
#   1. checks Docker is running
#   2. starts local Supabase if it is not running
#   3. checks ports 8010 (backend) and 5173 (frontend) are free
#   4. opens the backend and the frontend in two new terminal windows
#
# It never stops or kills any process. If a port is busy it shows which
# program is using it and exits.
#
# Usage (from the project root):
#   powershell -ExecutionPolicy Bypass -File scripts\start-dev.ps1

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$Supabase = 'supabase@3.8.0'
$Ports = @(
    @{ Port = 8010; Name = 'backend' },
    @{ Port = 5173; Name = 'frontend' }
)

function Stop-WithError([string]$Message) {
    Write-Host ''
    Write-Host "ERROR: $Message" -ForegroundColor Red
    exit 1
}

function Write-Step([string]$Message) {
    Write-Host "==> $Message" -ForegroundColor Cyan
}

Set-Location $Root

# 1. Docker
Write-Step 'Checking Docker'
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Stop-WithError 'Docker is not installed or not on PATH. Install Docker Desktop and try again.'
}
& docker info --format '{{.ServerVersion}}' *> $null
if ($LASTEXITCODE -ne 0) {
    Stop-WithError 'Docker is not running. Start Docker Desktop, wait until it says "Engine running", then run this script again.'
}
Write-Host '    Docker is running.'

# 2. Local Supabase
# The CLI writes its progress to stderr, which PowerShell would otherwise turn
# into a terminating error here, so only the exit code is trusted.
Write-Step 'Checking local Supabase'
$ErrorActionPreference = 'Continue'
& npx --yes $Supabase status *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host '    Not running. Starting it (the first start can take a few minutes)...'
    & npx --yes $Supabase start 2>&1 |
        Where-Object { $_ -notmatch '"(ANON_KEY|SERVICE_ROLE_KEY|JWT_SECRET|PUBLISHABLE_KEY|SECRET_KEY|S3_PROTOCOL)' } |
        ForEach-Object { Write-Host "    $_" }
    if ($LASTEXITCODE -ne 0) {
        Stop-WithError "'npx $Supabase start' failed. Read the message above."
    }
} else {
    Write-Host '    Local Supabase is already running.'
}
$ErrorActionPreference = 'Stop'

# 3. Ports
Write-Step 'Checking ports'
$busy = $false
foreach ($p in $Ports) {
    $conns = @(Get-NetTCPConnection -LocalPort $p.Port -State Listen -ErrorAction SilentlyContinue)
    if ($conns.Count -eq 0) {
        Write-Host ("    Port {0} ({1}) is free." -f $p.Port, $p.Name)
        continue
    }
    $busy = $true
    foreach ($procId in ($conns | Select-Object -ExpandProperty OwningProcess -Unique)) {
        $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
        $procName = if ($proc) { $proc.ProcessName } else { 'unknown' }
        $cmd = ''
        try {
            $cmd = (Get-CimInstance Win32_Process -Filter "ProcessId = $procId" -ErrorAction Stop).CommandLine
        } catch { }
        Write-Host ("    Port {0} ({1}) is in use by PID {2} ({3})" -f $p.Port, $p.Name, $procId, $procName) -ForegroundColor Yellow
        if ($cmd) { Write-Host "      $cmd" -ForegroundColor Yellow }
    }
}
if ($busy) {
    Stop-WithError 'A required port is busy. Close that program yourself (this script never stops processes), then run the script again.'
}

# 4. Prerequisites for the two apps
$Python = Join-Path $Root 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $Python)) {
    Stop-WithError 'backend\.venv not found. Create it first: cd backend; python -m venv .venv; .venv\Scripts\pip install -r requirements-dev.txt'
}
if (-not (Test-Path (Join-Path $Root 'frontend\node_modules'))) {
    Stop-WithError 'frontend\node_modules not found. Run: cd frontend; npm install'
}
if (-not (Test-Path (Join-Path $Root '.env'))) {
    Stop-WithError '.env not found in the project root. Copy .env.example to .env and fill it in.'
}

# 5. Open the two terminals
Write-Step 'Opening backend (http://localhost:8010) and frontend (http://localhost:5173)'
$backendDir = Join-Path $Root 'backend'
$frontendDir = Join-Path $Root 'frontend'
$backendCmd = "`$Host.UI.RawUI.WindowTitle = 'Hiring backend :8010'; Set-Location '$backendDir'; & '$Python' -m uvicorn app.main:app --reload --port 8010"
$frontendCmd = "`$Host.UI.RawUI.WindowTitle = 'Hiring frontend :5173'; Set-Location '$frontendDir'; npm run dev"
Start-Process powershell -ArgumentList '-NoExit', '-Command', $backendCmd | Out-Null
Start-Process powershell -ArgumentList '-NoExit', '-Command', $frontendCmd | Out-Null

Write-Host ''
Write-Host 'Started. Open http://localhost:5173 in your browser.' -ForegroundColor Green
Write-Host 'To stop: press Ctrl+C in each of the two new windows. Local Supabase keeps running (stop it with: npx supabase@3.8.0 stop).'
