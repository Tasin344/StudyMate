<# 
.SYNOPSIS
    Start StudyMate on Windows - installs and configures everything automatically.

.DESCRIPTION
    This script will:
    1. Install Python (via winget/chocolatey) if missing
    2. Install MariaDB (via winget/chocolatey) if missing, create database and user
    3. Install Redis (via winget/chocolatey) if missing
    4. Create Python virtual environment and install dependencies
    5. Run Django migrations
    6. Start MariaDB, Redis, and Django dev server

.PARAMETER NoMariaDB
    Skip MariaDB installation (use existing)

.PARAMETER NoRedis
    Skip Redis installation (use existing)

.PARAMETER E2E
    Also start e2e server on port 8020

.EXAMPLE
    .\start_studymate.ps1

.EXAMPLE
    .\start_studymate.ps1 -E2E
#>

param(
    [switch]$NoMariaDB,
    [switch]$NoRedis,
    [switch]$E2E
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$APP_DIR = "C:\StudyMate"
$VENV_DIR = "$APP_DIR\.venv"
$LOGS_DIR = "$env:LOCALAPPDATA\StudyMate\logs"
$DB_DIR = "$env:LOCALAPPDATA\StudyMate\mariadb"
$REDIS_DIR = "$env:LOCALAPPDATA\StudyMate\redis"

function Write-Status($msg) { Write-Host "[$(Get-Date -Format 'HH:mm:ss')] $msg" -ForegroundColor Cyan }
function Write-Success($msg) { Write-Host "  [OK] $msg" -ForegroundColor Green }
function Write-ErrorMsg($msg) { Write-Host "  [ERR] $msg" -ForegroundColor Red }
function Write-Warning($msg) { Write-Host "  [WARN] $msg" -ForegroundColor Yellow }

function Test-Port($port) {
    try { $socket = New-Object Net.Sockets.TcpClient; $socket.Connect("127.0.0.1", $port); $socket.Close(); return $true }
    catch { return $false }
}

function Wait-Port($port, $name, $timeout = 30) {
    for ($i = 0; $i -lt $timeout; $i++) {
        if (Test-Port $port) { Write-Success ("$name: up (port " + $port + ")"); return $true }
        Start-Sleep 1
    }
    Write-ErrorMsg ("$name: NOT UP after " + $timeout + "s")
    return $false
}

function Get-PackageManager {
    if (Get-Command winget -ea 0) { return "winget" }
    if (Get-Command choco -ea 0) { return "choco" }
    if (Get-Command scoop -ea 0) { return "scoop" }
    return $null
}

function Install-Package($name, $id) {
    $pm = Get-PackageManager
    if (-not $pm) { throw "No package manager found. Install winget, chocolatey, or scoop." }
    Write-Status "Installing $name via $pm..."
    switch ($pm) {
        "winget" { winget install --id $id --accept-source-agreements --accept-package-agreements }
        "choco"  { choco install $id -y }
        "scoop"  { scoop install $id }
    }
    Write-Success "$name installed"
}

function Ensure-Python {
    if (Get-Command python -ea 0) {
        $ver = python --version
        Write-Success "Python found: $ver"
        return
    }
    Write-Status "Python not found, installing..."
    Install-Package "Python" "Python.Python.3.12"
    # Refresh PATH
    $env:PATH = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
    if (-not (Get-Command python -ea 0)) { throw "Python install failed - restart terminal and re-run" }
    Write-Success "Python ready"
}

function Ensure-MariaDB {
    if ($NoMariaDB) { Write-Warning "Skipping MariaDB (--NoMariaDB)"; return }
    
    if (Test-Port 3306) { Write-Success "MariaDB already running on 3306"; return }
    
    $svc = Get-Service -Name "MariaDB" -ea 0
    if ($svc) {
        if ($svc.Status -ne "Running") { Start-Service $svc -ErrorAction SilentlyContinue }
        if (Wait-Port 3306 "MariaDB" 20) { return }
    }
    
    Write-Status "MariaDB not running, installing..."
    Install-Package "MariaDB" "MariaDB.Server"
    
    $svc = Get-Service -Name "MariaDB" -ea 0
    if ($svc) { Set-Service $svc -StartupType Automatic; Start-Service $svc }
    
    if (-not (Wait-Port 3306 "MariaDB" 30)) { throw "MariaDB failed to start" }
    
    # Create database and user
    Write-Status "Creating database and user..."
    $sql = @"
CREATE DATABASE IF NOT EXISTS studymate CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS 'studymate'@'localhost' IDENTIFIED WITH mysql_native_password BY 'studymate_pass';
GRANT ALL PRIVILEGES ON studymate.* TO 'studymate'@'localhost';
FLUSH PRIVILEGES;
"@
    # Execute SQL; if first attempt fails (no root password), try without -p
    $exitCode = 0
    $sql | mysql -u root -p"" 2>$null
    if ($LASTEXITCODE -ne 0) {
        $sql | mysql -u root -e $sql
    }
    Write-Success "Database 'studymate' and user 'studymate' ready"
}

function Ensure-Redis {
    if ($NoRedis) { Write-Warning "Skipping Redis (--NoRedis)"; return }
    
    if (Test-Port 6379) { Write-Success "Redis already running on 6379"; return }
    
    $svc = Get-Service -Name "Redis" -ea 0
    if ($svc) {
        if ($svc.Status -ne "Running") { Start-Service $svc -ErrorAction SilentlyContinue }
        if (Wait-Port 6379 "Redis" 10) { return }
    }
    
    Write-Status "Redis not running, installing..."
    Install-Package "Redis" "Redis.Redis"
    
    $svc = Get-Service -Name "Redis" -ea 0
    if ($svc) { Set-Service $svc -StartupType Automatic; Start-Service $svc }
    
    if (-not (Wait-Port 6379 "Redis" 15)) { throw "Redis failed to start" }
    Write-Success "Redis ready"
}

function Setup-PythonEnv {
    Write-Status "Setting up Python virtual environment..."
    if (-not (Test-Path "$VENV_DIR\Scripts\python.exe")) {
        python -m venv "$VENV_DIR"
        Write-Success "Virtual environment created"
    }
    
    $pip = "$VENV_DIR\Scripts\pip.exe"
    & $pip install --upgrade pip setuptools wheel -q
    & $pip install -r "$APP_DIR\requirements.txt" -q
    Write-Success "Dependencies installed"
}

function Run-Migrations {
    Write-Status "Running Django migrations..."
    $python = "$VENV_DIR\Scripts\python.exe"
    $env:DB_HOST = "127.0.0.1"
    $env:DB_PORT = "3306"
    $env:DB_NAME = "studymate"
    $env:DB_USER = "studymate"
    $env:DB_PASSWORD = "studymate_pass"
    $env:DJANGO_SETTINGS_MODULE = "studymate.settings"
    $env:AI_PROVIDER = "local"  # Use offline provider by default
    
    & $python "$APP_DIR\manage.py" migrate --noinput
    Write-Success "Migrations complete"
}

function Create-Superuser {
    $python = "$VENV_DIR\Scripts\python.exe"
    $script = @"
from django.contrib.auth import get_user_model
User = get_user_model()
if not User.objects.filter(username='admin').exists():
    User.objects.create_superuser('admin', 'admin@local', 'Sm-Hyb2eqog6ggF5koo')
    print('Superuser created')
else:
    print('Superuser exists')
"@
    & $python "$APP_DIR\manage.py" shell -c $script
}

function Start-Services {
    Write-Status "Starting services..."
    
    # Start Django dev server
    $python = "$VENV_DIR\Scripts\python.exe"
    $env:DB_HOST = "127.0.0.1"
    $env:DB_PORT = "3306"
    $env:DB_NAME = "studymate"
    $env:DB_USER = "studymate"
    $env:DB_PASSWORD = "studymate_pass"
    $env:DJANGO_SETTINGS_MODULE = "studymate.settings"
    $env:AI_PROVIDER = "local"
    
    $logFile = "$LOGS_DIR\runserver.log"
    New-Item -ItemType Directory -Force -Path $LOGS_DIR | Out-Null
    
    $proc = Start-Process $python -ArgumentList "manage.py", "runserver", "127.0.0.1:8000" `
        -WorkingDirectory $APP_DIR -RedirectStandardOutput $logFile -RedirectStandardError $logFile `
        -WindowStyle Hidden -PassThru
    
    Write-Success "Django dev server started (PID $($proc.Id))"
    
    if (-not (Wait-Port 8000 "Dev server" 60)) {
        Write-ErrorMsg "Dev server failed to start. Check $logFile"
        exit 1
    }
    
    # Health check
    for ($i = 0; $i -lt 30; $i++) {
        try {
            $resp = Invoke-WebRequest -Uri "http://127.0.0.1:8000/health/" -TimeoutSec 5 -ErrorAction Stop
            if ($resp.StatusCode -eq 200) { Write-Success "Health check: OK"; break }
        } catch { }
        Start-Sleep 1
    }
    
    # Optional E2E server
    if ($E2E) {
        $e2eLog = "$LOGS_DIR\e2e8020.log"
        $proc2 = Start-Process $python -ArgumentList "manage.py", "runserver", "127.0.0.1:8020", "--noreload" `
            -WorkingDirectory $APP_DIR -RedirectStandardOutput $e2eLog -RedirectStandardError $e2eLog `
            -WindowStyle Hidden -PassThru
        Write-Success "E2E server started on :8020 (PID $($proc2.Id))"
        Wait-Port 8020 "E2E server" 30
    }
}

# ==================== MAIN ====================
Write-Host "`n=== StudyMate Windows Launcher ===" -ForegroundColor Magenta

# 1. Ensure Python
Ensure-Python

# 2. Ensure MariaDB
Ensure-MariaDB

# 3. Ensure Redis
Ensure-Redis

# 4. Setup project
if (-not (Test-Path $APP_DIR)) {
    Write-Error "Project not found at $APP_DIR. Clone the repo first."
    exit 1
}

Setup-PythonEnv
Run-Migrations
Create-Superuser

# 5. Start services
Start-Services

Write-Host "`n=== All services running ===" -ForegroundColor Green
Write-Host "  StudyMate:    http://127.0.0.1:8000/"
Write-Host "  Admin login:  admin / Sm-Hyb2eqog6ggF5koo"
Write-Host "  phpMyAdmin:   (install separately) or use MariaDB CLI"
Write-Host "  DB:           studymate / studymate_pass on localhost:3306"
Write-Host "  Logs:         $LOGS_DIR"
Write-Host "`nPress Ctrl+C to stop the server..."
Write-Host "`n"

# Keep script alive while server runs
try { while ($true) { Start-Sleep 3600 } }
catch { Write-Host "`nShutting down..." }