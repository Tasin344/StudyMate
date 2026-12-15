@echo off
REM =====================================================================
REM StudyMate Windows Launcher (batch version)
REM =====================================================================
REM Usage: start_studymate.bat [--no-mariadb] [--no-redis] [--e2e]
REM =====================================================================

setlocal enabledelayedexpansion

REM Use script's directory as project root (works from any location)
SET "APP_DIR=%~dp0"
IF "%APP_DIR:~-1%"=="\" SET "APP_DIR=%APP_DIR:~0,-1%"
SET VENV_DIR=%APP_DIR%\.venv
SET LOGS_DIR=%LOCALAPPDATA%\StudyMate\logs
SET PYTHON_CMD=python

REM Parse arguments
SET NO_MARIADB=0
SET NO_REDIS=0
SET E2E=0
for %%a in (%*) do (
    if "%%a"=="--no-mariadb" set NO_MARIADB=1
    if "%%a"=="--no-redis" set NO_REDIS=1
    if "%%a"=="--e2e" set E2E=1
)

echo =====================================================================
echo StudyMate Windows Launcher
echo =====================================================================

REM 1. Check Python
echo Checking Python...
python --version >nul 2>&1
if errorlevel 1 (
    echo Python not found. Please install Python 3.12+ from python.org
    echo or run: winget install Python.Python.3.12
    pause
    exit /b 1
)
echo Python OK

REM 2. Check MariaDB (port 3306)
if %NO_MARIADB%==0 (
    echo Checking MariaDB...
    netstat -an | findstr :3306 >nul
    if errorlevel 1 (
        echo MariaDB not running. Starting service...
        net start MariaDB >nul 2>&1
        timeout /t 5 >nul
        netstat -an | findstr :3306 >nul
        if errorlevel 1 (
            echo MariaDB service not found. Please install MariaDB:
            echo   winget install MariaDB.Server
            pause
            exit /b 1
        )
    )
    echo MariaDB OK
) else (
    echo Skipping MariaDB (--no-mariadb)
)

REM 3. Check Redis (port 6379)
if %NO_REDIS%==0 (
    echo Checking Redis...
    netstat -an | findstr :6379 >nul
    if errorlevel 1 (
        echo Redis not running. Starting service...
        net start Redis >nul 2>&1
        timeout /t 3 >nul
        netstat -an | findstr :6379 >nul
        if errorlevel 1 (
            echo Redis service not found. Please install Redis:
            echo   winget install Redis.Redis
            pause
            exit /b 1
        )
    )
    echo Redis OK
) else (
    echo Skipping Redis (--no-redis)
)

REM 4. Check project directory
if not exist "%APP_DIR%" (
    echo Project not found at %APP_DIR%
    echo Clone the repo first: git clone ^<your-repo^> %APP_DIR%
    pause
    exit /b 1
)

REM 5. Setup .env file if missing
echo Checking .env file...
if not exist "%APP_DIR%\.env" (
    echo Creating .env file...
    (
        echo DJANGO_DEBUG=1
        echo DJANGO_SECRET_KEY=dev-secret-key-change-in-production
        echo DB_HOST=127.0.0.1
        echo DB_PORT=3306
        echo DB_NAME=studymate
        echo DB_USER=studymate
        echo DB_PASSWORD=studymate_pass
        echo DJANGO_SETTINGS_MODULE=studymate.settings
        echo AI_PROVIDER=local
        echo REDIS_URL=redis://127.0.0.1:6379/0
    ) > "%APP_DIR%\.env"
    echo .env created with development defaults
) else (
    echo .env exists
)

REM 5b. Create database and user with correct authentication plugin
echo Creating database and user...

REM Find mysql.exe dynamically - try PATH first, then common locations, then where.exe /R
SET "MYSQL_CMD="
where.exe mysql >nul 2>&1 && SET "MYSQL_CMD=mysql"

IF NOT DEFINED MYSQL_CMD (
    REM Search common MariaDB install locations
    FOR %%D IN (
        "C:\Program Files\MariaDB"
        "C:\Program Files\MariaDB 11.5"
        "C:\Program Files\MariaDB 11.4"
        "C:\Program Files\MariaDB 11.3"
        "C:\Program Files\MariaDB 11.2"
        "C:\Program Files\MariaDB 11.1"
        "C:\Program Files\MariaDB 10.11"
        "C:\Program Files\MariaDB 10.10"
        "C:\Program Files (x86)\MariaDB"
        "C:\Program Files (x86)\MariaDB 11.5"
    ) DO (
        IF EXIST "%%D\bin\mysql.exe" SET "MYSQL_CMD=%%D\bin\mysql.exe"
    )
)

IF NOT DEFINED MYSQL_CMD (
    REM Fallback: use where.exe to find mysql in PATH and App Paths
    FOR /F "delims=" %%F IN ('where.exe mysql 2^>nul') DO (
        IF NOT DEFINED MYSQL_CMD SET "MYSQL_CMD=%%F"
    )
)

IF NOT DEFINED MYSQL_CMD (
    echo mysql.exe not found in PATH. Trying common install locations...
    REM Try common install locations explicitly
    IF EXIST "C:\xampp\mysql\bin\mysql.exe" SET "MYSQL_CMD=C:\xampp\mysql\bin\mysql.exe"
    IF EXIST "C:\Program Files\MariaDB\bin\mysql.exe" SET "MYSQL_CMD=C:\Program Files\MariaDB\bin\mysql.exe"
    IF EXIST "C:\Program Files\MariaDB 11.5\bin\mysql.exe" SET "MYSQL_CMD=C:\Program Files\MariaDB 11.5\bin\mysql.exe"
    IF EXIST "C:\Program Files\MariaDB 11.4\bin\mysql.exe" SET "MYSQL_CMD=C:\Program Files\MariaDB 11.4\bin\mysql.exe"
    IF EXIST "C:\Program Files\MariaDB 11.3\bin\mysql.exe" SET "MYSQL_CMD=C:\Program Files\MariaDB 11.3\bin\mysql.exe"
    IF EXIST "C:\Program Files\MariaDB 11.2\bin\mysql.exe" SET "MYSQL_CMD=C:\Program Files\MariaDB 11.2\bin\mysql.exe"
    IF EXIST "C:\Program Files\MariaDB 11.1\bin\mysql.exe" SET "MYSQL_CMD=C:\Program Files\MariaDB 11.1\bin\mysql.exe"
    IF EXIST "C:\Program Files\MariaDB 10.11\bin\mysql.exe" SET "MYSQL_CMD=C:\Program Files\MariaDB 10.11\bin\mysql.exe"
    IF EXIST "C:\Program Files (x86)\MariaDB\bin\mysql.exe" SET "MYSQL_CMD=C:\Program Files (x86)\MariaDB\bin\mysql.exe"
    IF EXIST "C:\Program Files (x86)\MariaDB 11.5\bin\mysql.exe" SET "MYSQL_CMD=C:\Program Files (x86)\MariaDB 11.5\bin\mysql.exe"
)

IF NOT DEFINED MYSQL_CMD (
    echo mysql.exe not found. Please add MariaDB bin to PATH or install MariaDB client tools.
    echo You can also run: where.exe mysql
    pause
    exit /b 1
)

echo Using mysql: %MYSQL_CMD%
echo Creating database and user...
"%MYSQL_CMD%" -u root -e "CREATE DATABASE IF NOT EXISTS studymate CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci; CREATE USER IF NOT EXISTS 'studymate'@'localhost' IDENTIFIED BY 'studymate_pass'; GRANT ALL PRIVILEGES ON studymate.* TO 'studymate'@'localhost'; FLUSH PRIVILEGES;" 2>nul || "%MYSQL_CMD%" -u root -p"" -e "CREATE DATABASE IF NOT EXISTS studymate CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci; CREATE USER IF NOT EXISTS 'studymate'@'localhost' IDENTIFIED BY 'studymate_pass'; GRANT ALL PRIVILEGES ON studymate.* TO 'studymate'@'localhost'; FLUSH PRIVILEGES;"
echo Database and user ready

REM 6. Setup virtual environment
echo Setting up virtual environment...
if not exist "%VENV_DIR%\Scripts\python.exe" (
    python -m venv "%VENV_DIR%"
)
call "%VENV_DIR%\Scripts\activate.bat"

echo Installing/updating dependencies...
pip install --upgrade pip setuptools wheel -q
pip install -r "%APP_DIR%\requirements.txt" -q

REM 7. Run migrations (env vars from .env will be loaded by Django)
echo Running migrations...
python "%APP_DIR%\manage.py" migrate --noinput

REM 7b. Create/reset demo user
echo Creating demo user...
python "%APP_DIR%\manage.py" seed_showcase --reset --username demo

REM 8. Create superuser if needed
echo Creating admin user if needed...
python "%APP_DIR%\manage.py" shell -c "from django.contrib.auth import get_user_model; User=get_user_model(); User.objects.filter(username='admin').exists() or User.objects.create_superuser('admin', 'admin@local', 'Sm-Hyb2eqog6ggF5koo')"

REM 9. Start Django server
echo Starting Django server on http://127.0.0.1:8000/ ...
if not exist "%LOGS_DIR%" mkdir "%LOGS_DIR%"

REM Use cmd /c with proper quoting for redirection
start "StudyMate Server" /b cmd /c "cd /d "%APP_DIR%" && "%VENV_DIR%\Scripts\python.exe" manage.py runserver 127.0.0.1:8000 > "%LOGS_DIR%\runserver.log" 2>&1"

REM Wait for server
echo Waiting for server to start...
for /l %%i in (1,1,60) do (
    curl -s http://127.0.0.1:8000/health/ >nul 2>&1 && goto :server_up
    timeout /t 1 >nul
)
echo Server failed to start. Check %LOGS_DIR%\runserver.log
pause
exit /b 1

:server_up
echo.
echo =====================================================================
echo All services running!
echo =====================================================================
echo StudyMate:    http://127.0.0.1:8000/
echo Admin login:  admin / Sm-Hyb2eqog6ggF5koo
echo Database:     studymate / studymate_pass on localhost:3306
echo Logs:         %LOGS_DIR%
echo =====================================================================
echo.
echo Press Ctrl+C to stop the server...
echo.

REM Keep window open
if %E2E%==1 (
    echo Starting E2E server on :8020...
    start "StudyMate E2E" /b cmd /c "cd /d "%APP_DIR%" && "%VENV_DIR%\Scripts\python.exe" manage.py runserver 127.0.0.1:8020 --noreload > "%LOGS_DIR%\e2e8020.log" 2>&1"
)

pause